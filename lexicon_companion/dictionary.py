"""Dictionary lookups.

Free mode uses the Free Dictionary API (https://dictionaryapi.dev), which needs no key
and no account. Only the word being looked up is sent; nothing about the user, the
sentence or the book. Lookups are cached in the local database, so a word is fetched
at most once, and the user can always save a word with their own meaning when the
dictionary is off, slow, down, or doesn't know the word.

Providers:
  ``free``          the Free Dictionary API (default)
  ``off``           no lookups at all; the user writes every meaning
  ``fixture:PATH``  a local JSON file, used by the tests and for offline demos

Hindi words are looked up in English Wiktionary (its Hindi sections, with English
meanings) through Wikimedia's REST API, also free and without an account.
"""

from __future__ import annotations

import html
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol
from urllib.parse import quote

import httpx

from .text import lemma_candidates, related, word_key


@dataclass
class Sense:
    part_of_speech: str
    definition: str
    example: str = ""


@dataclass
class Entry:
    headword: str
    phonetic: str = ""
    audio_url: str = ""
    senses: list[Sense] = field(default_factory=list)


@dataclass
class Lookup:
    """status: ``ok``, ``not_found``, ``error`` (network, timeout, bad reply) or ``off``."""

    status: str
    entries: list[Entry] = field(default_factory=list)
    matched: str = ""  # the form that was found, e.g. "ameliorate" for "ameliorated"
    message: str = ""

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "matched": self.matched,
            "message": self.message,
            "entries": [
                {
                    "headword": e.headword,
                    "phonetic": e.phonetic,
                    "audio_url": e.audio_url,
                    "senses": [s.__dict__ for s in e.senses],
                }
                for e in self.entries
            ],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Lookup":
        return cls(
            status=d["status"],
            matched=d.get("matched", ""),
            message=d.get("message", ""),
            entries=[
                Entry(
                    headword=e["headword"],
                    phonetic=e.get("phonetic", ""),
                    audio_url=e.get("audio_url", ""),
                    senses=[Sense(**s) for s in e.get("senses", [])],
                )
                for e in d.get("entries", [])
            ],
        )


class Provider(Protocol):
    name: str

    def fetch(self, term: str) -> Lookup: ...


def _whole(phonetic: object) -> str:
    """A pronunciation of the whole word, or "". Drops suffix fragments like "/-ət/"."""
    text = str(phonetic or "").strip()
    return "" if text.strip("/[] ").startswith(("-", "‐")) else text


def parse_free_dictionary(payload: object) -> list[Entry]:
    """Turn a Free Dictionary API reply into entries, ignoring anything malformed."""
    entries: list[Entry] = []
    if not isinstance(payload, list):
        return entries
    for raw in payload:
        if not isinstance(raw, dict):
            continue
        phonetic = _whole(raw.get("phonetic"))
        audio = ""
        for ph in raw.get("phonetics") or []:
            if not isinstance(ph, dict):
                continue
            phonetic = phonetic or _whole(ph.get("text"))
            if not audio and ph.get("audio"):
                audio = ph["audio"]
        senses: list[Sense] = []
        for meaning in raw.get("meanings") or []:
            if not isinstance(meaning, dict):
                continue
            pos = str(meaning.get("partOfSpeech") or "")
            for d in meaning.get("definitions") or []:
                if isinstance(d, dict) and d.get("definition"):
                    senses.append(Sense(pos, str(d["definition"]).strip(), str(d.get("example") or "").strip()))
        if senses:
            entries.append(Entry(str(raw.get("word") or ""), str(phonetic), str(audio), senses))
    return entries


class FreeDictionary:
    name = "free"
    url = "https://api.dictionaryapi.dev/api/v2/entries/en/"

    def __init__(self, timeout: float = 6.0, client: httpx.Client | None = None):
        self.client = client or httpx.Client(
            timeout=httpx.Timeout(timeout, connect=3.0),
            headers={"User-Agent": "lexicon-companion (self-hosted)"},
        )

    def fetch(self, term: str) -> Lookup:
        try:
            r = self.client.get(self.url + quote(term, safe=""))
        except httpx.HTTPError as exc:
            return Lookup("error", message=f"The dictionary could not be reached ({type(exc).__name__}).")
        if r.status_code == 404:
            return Lookup("not_found")
        if r.status_code != 200:
            return Lookup("error", message=f"The dictionary replied with an error ({r.status_code}).")
        try:
            entries = parse_free_dictionary(r.json())
        except ValueError:
            return Lookup("error", message="The dictionary sent a reply that could not be read.")
        return Lookup("ok", entries) if entries else Lookup("not_found")


class FixtureDictionary:
    """Reads ``{"word": [Free Dictionary API entries]}`` from a JSON file.

    Special keys for tests: a term listed under ``"__errors__"`` fails like a network
    error; one under ``"__slow__"`` sleeps ``"__slow_seconds__"`` first.
    """

    name = "fixture"

    def __init__(self, path: str | Path):
        self.data = json.loads(Path(path).read_text(encoding="utf-8"))

    def fetch(self, term: str) -> Lookup:
        key = word_key(term)
        if key in self.data.get("__slow__", []):
            time.sleep(float(self.data.get("__slow_seconds__", 3)))
        if key in self.data.get("__errors__", []):
            return Lookup("error", message="The dictionary could not be reached (fixture error).")
        raw = self.data.get(key)
        if raw is None:
            return Lookup("not_found")
        entries = parse_free_dictionary(raw)
        return Lookup("ok", entries) if entries else Lookup("not_found")


_TAG = re.compile(r"<[^>]+>")


def _plain(fragment: object) -> str:
    """Wiktionary definitions come as small HTML fragments: keep the text only."""
    return re.sub(r"\s+", " ", html.unescape(_TAG.sub("", str(fragment or "")))).strip()


def parse_wiktionary(payload: object, language: str, term: str) -> list[Entry]:
    """Entries for one language from a Wikimedia REST ``page/definition`` reply."""
    if not isinstance(payload, dict):
        return []
    senses: list[Sense] = []
    for section in payload.get(language) or []:
        if not isinstance(section, dict):
            continue
        pos = str(section.get("partOfSpeech") or "").lower()
        for d in section.get("definitions") or []:
            if not isinstance(d, dict):
                continue
            text = _plain(d.get("definition"))
            if not text:
                continue
            examples = [_plain(x) for x in d.get("examples") or [] if isinstance(x, str)]
            senses.append(Sense(pos, text, next((x for x in examples if x), "")))
    return [Entry(term, "", "", senses)] if senses else []


class Wiktionary:
    """English Wiktionary's sections for one language (``hi``), English meanings."""

    url = "https://en.wiktionary.org/api/rest_v1/page/definition/"

    def __init__(self, language: str = "hi", timeout: float = 6.0, client: httpx.Client | None = None):
        self.language = language
        self.name = f"wiktionary-{language}"
        self.client = client or httpx.Client(
            timeout=httpx.Timeout(timeout, connect=3.0),
            headers={"User-Agent": "lexicon-companion (self-hosted)"},
        )

    def parse(self, payload: object, term: str) -> Lookup:
        entries = parse_wiktionary(payload, self.language, term)
        return Lookup("ok", entries) if entries else Lookup("not_found")

    def fetch(self, term: str) -> Lookup:
        try:
            r = self.client.get(self.url + quote(term, safe=""))
        except httpx.HTTPError as exc:
            return Lookup("error", message=f"Wiktionary could not be reached ({type(exc).__name__}).")
        if r.status_code == 404:
            return Lookup("not_found")
        if r.status_code != 200:
            return Lookup("error", message=f"Wiktionary replied with an error ({r.status_code}).")
        try:
            return self.parse(r.json(), term)
        except ValueError:
            return Lookup("error", message="Wiktionary sent a reply that could not be read.")


class FixtureWiktionary(Wiktionary):
    """Reads ``{"word": <REST page/definition reply>}``; ``__errors__`` and ``__slow__``
    work as in :class:`FixtureDictionary`."""

    def __init__(self, path: str | Path, language: str = "hi"):
        self.language = language
        self.name = f"fixture-{language}"
        self.data = json.loads(Path(path).read_text(encoding="utf-8"))

    def fetch(self, term: str) -> Lookup:
        key = word_key(term)
        if key in self.data.get("__slow__", []):
            time.sleep(float(self.data.get("__slow_seconds__", 3)))
        if key in self.data.get("__errors__", []):
            return Lookup("error", message="Wiktionary could not be reached (fixture error).")
        raw = self.data.get(key)
        return Lookup("not_found") if raw is None else self.parse(raw, term)


class NoDictionary:
    name = "off"

    def fetch(self, term: str) -> Lookup:
        return Lookup("off", message="Dictionary lookups are switched off.")


def make_provider(spec: str) -> Provider:
    spec = (spec or "free").strip()
    if spec == "off":
        return NoDictionary()
    if spec.startswith("fixture:"):
        return FixtureDictionary(spec.split(":", 1)[1])
    if spec == "free":
        return FreeDictionary()
    raise ValueError(f"Unknown dictionary provider {spec!r}; use 'free', 'off' or 'fixture:PATH'.")


def make_hindi_provider(spec: str) -> Provider:
    """``wiktionary`` (default), ``off``, or ``fixture:PATH`` (Wiktionary-shaped JSON)."""
    spec = (spec or "wiktionary").strip()
    if spec == "off":
        return NoDictionary()
    if spec.startswith("fixture:"):
        return FixtureWiktionary(spec.split(":", 1)[1])
    if spec == "wiktionary":
        return Wiktionary("hi")
    raise ValueError(f"Unknown Hindi dictionary {spec!r}; use 'wiktionary', 'off' or 'fixture:PATH'.")


# Wiktionary gives many inflected forms an entry of their own whose only meaning points
# at the base word: "simple past tense and past participle of ameliorate", "plural of
# ...", "In an obdurate manner." These patterns pick out that base word.
_FORM_OF = re.compile(
    r"\b(?:plural|singular|tense|participle|comparative|superlative|inflection)\b[^.;]*?\bof\s+"
    r"([a-z][a-z'-]*)\s*[.;:]?\s*$"
)
_MANNER_OF = re.compile(r"^in an? ([a-z][a-z'-]*) (?:manner|way)\s*[.;]?\s*$")


def form_of_base(lookup: Lookup, key: str) -> str:
    """The base word when *every* meaning found for ``key`` just points at it, else "".

    Only a base that looks like an inflection of ``key`` counts, so "found" (past tense
    of "find") or "building" (also a noun) are never folded into another word.
    """
    bases = set()
    for entry in lookup.entries:
        for sense in entry.senses:
            text = sense.definition.strip().lower()
            m = _FORM_OF.search(text) or _MANNER_OF.match(text)
            if not m:
                return ""
            bases.add(m.group(1))
    if len(bases) != 1:
        return ""
    base = bases.pop()
    return base if related(key, base) else ""


# Hindi inflections on Wiktionary: "oblique plural of किताब (kitāb)", "inflection of लड़का".
_HI_FORM_OF = re.compile(
    r"\b(?:plural|singular|oblique|vocative|inflection|form|feminine|masculine|participle|"
    r"perfective|imperfective|habitual|tense)\b[^.;]*?\bof\s+([\u0900-\u097f]+)"
)


def hindi_form_of_base(lookup: Lookup) -> str:
    bases = set()
    for entry in lookup.entries:
        for sense in entry.senses:
            m = _HI_FORM_OF.search(sense.definition.lower())
            if not m:
                return ""
            bases.add(m.group(1))
    return bases.pop() if len(bases) == 1 else ""


def lookup_with_inflections(provider: Provider, term: str, language: str = "en") -> Lookup:
    """Look the term up; if unknown, or if it is only listed as an inflection, use the
    base form instead (ameliorated -> ameliorate). ``matched`` says which form was used."""
    first = provider.fetch(term)
    if first.status == "ok":
        first.matched = term
        base = hindi_form_of_base(first) if language == "hi" else form_of_base(first, word_key(term))
        if base:
            result = provider.fetch(base)
            if result.status == "ok":
                result.matched = base
                return result
        return first
    if first.status != "not_found":
        return first
    for candidate in lemma_candidates(word_key(term), language)[:4]:
        result = provider.fetch(candidate)
        if result.status == "ok":
            result.matched = candidate
            return result
        if result.status == "error":
            return result
    return first
