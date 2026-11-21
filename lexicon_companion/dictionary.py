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
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol
from urllib.parse import quote

import httpx

from .text import lemma_candidates, word_key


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


def lookup_with_inflections(provider: Provider, term: str) -> Lookup:
    """Look the term up; if unknown, try its likely base forms (ameliorated -> ameliorate)."""
    first = provider.fetch(term)
    if first.status != "not_found":
        if first.status == "ok":
            first.matched = term
        return first
    for candidate in lemma_candidates(word_key(term))[:4]:
        result = provider.fetch(candidate)
        if result.status == "ok":
            result.matched = candidate
            return result
        if result.status == "error":
            return result
    return first
