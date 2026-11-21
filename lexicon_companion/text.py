"""Text cleaning and word matching.

Words and sentences arrive typed on a phone, pasted from e-books, or copied from photos
(OCR). They carry curly quotes, odd dashes, non-breaking spaces, soft hyphens and stray
punctuation. Everything here is pure functions so it is easy to test.
"""

from __future__ import annotations

import re
import unicodedata

# Characters that look like a quote or apostrophe.
_SINGLE_QUOTES = "‘’‚‛′ʼ`´"
_DOUBLE_QUOTES = "“”„‟″«»"
# Characters that look like a hyphen inside a word (not the long dashes between words).
_HYPHENS = "‐‑‒−﹣－"
# Long dashes used between words.
_DASHES = "–—―"
# Invisible characters that sneak in from e-books and the web.
_INVISIBLE = "­​‌‍⁠﻿"

_TRANSLATE = {ord(c): "'" for c in _SINGLE_QUOTES}
_TRANSLATE.update({ord(c): '"' for c in _DOUBLE_QUOTES})
_TRANSLATE.update({ord(c): "-" for c in _HYPHENS})
_TRANSLATE.update({ord(c): None for c in _INVISIBLE})

_WS = re.compile(r"\s+")
# Punctuation to strip from the ends of a word: anything that is not a letter or digit.
_EDGE = re.compile(r"^[^\w]+|[^\w]+$", re.UNICODE)


def clean_text(value: str | None) -> str:
    """Tidy free text (a sentence, a title) without changing its meaning.

    Unicode NFC, invisible characters removed, every kind of whitespace (including
    non-breaking spaces and line breaks) collapsed to one space, ends trimmed.
    Curly quotes and dashes are kept: they belong to the sentence as printed.
    """
    if not value:
        return ""
    value = unicodedata.normalize("NFC", value)
    value = value.translate({ord(c): None for c in _INVISIBLE})
    return _WS.sub(" ", value).strip()


def clean_word(value: str | None) -> str:
    """The word as the user meant to type it, for display.

    Straightens quotes and in-word hyphens, strips surrounding punctuation and quotes
    (``"Obdurate,"`` -> ``Obdurate``), keeps the original capitalisation and accents.
    """
    value = clean_text(value)
    if not value:
        return ""
    value = value.translate(_TRANSLATE)
    # A long dash inside a "word" is almost always a pasted range; keep it as a hyphen.
    value = value.translate({ord(c): "-" for c in _DASHES})
    value = _EDGE.sub("", value)
    # In a word field, a hyphen with spaces round it ("well - known", or a word broken
    # across a line in a photo: "well- known") joins one hyphenated word.
    value = re.sub(r"\s*-\s*", "-", value)
    return _WS.sub(" ", value).strip()


def word_key(value: str | None) -> str:
    """The key that decides whether two spellings are the same saved word.

    ``Obdurate``, ``obdurate``, ``"obdurate,"`` and `` obdurate `` share one key.
    Accents are kept, so *résumé* and *resume* stay different words.
    """
    return clean_word(value).casefold()


def fold_accents(value: str) -> str:
    """Remove accents, used only to suggest a likely match, never to merge silently."""
    decomposed = unicodedata.normalize("NFKD", value)
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def fold_key(value: str | None) -> str:
    return fold_accents(word_key(value))


_VOWELS = set("aeiou")


def lemma_candidates(key: str) -> list[str]:
    """Likely base forms of an inflected English word, most likely first.

    Simple suffix rules, no dictionary: ``ameliorated`` -> ``ameliorate``,
    ``obdurately`` -> ``obdurate``, ``stopped`` -> ``stop``, ``studies`` -> ``study``.
    Candidates are only ever *suggestions* shown to the user, so a wrong guess is
    harmless. Phrases and very short words get none.
    """
    w = key
    if not w or " " in w or len(w) < 4 or not w.isalpha():
        return []
    out: list[str] = []

    def add(c: str) -> None:
        if len(c) >= 3 and c != w and c not in out:
            out.append(c)

    def undouble(stem: str) -> None:
        if len(stem) >= 3 and stem[-1] == stem[-2] and stem[-1] not in _VOWELS and stem[-1] not in "ls":
            add(stem[:-1])

    if w.endswith("ily"):
        add(w[:-3] + "y")
    if w.endswith("ally"):
        add(w[:-4])
        add(w[:-2])
    elif w.endswith("ly"):
        add(w[:-2])
        add(w[:-2] + "e")
    if w.endswith("ies") or w.endswith("ied"):
        add(w[:-3] + "y")
    if w.endswith("ed"):
        add(w[:-1])
        add(w[:-2])
        undouble(w[:-2])
    if w.endswith("ing"):
        add(w[:-3] + "e")
        add(w[:-3])
        undouble(w[:-3])
    if w.endswith("est"):
        add(w[:-3])
        add(w[:-2])
        undouble(w[:-3])
    elif w.endswith("er"):
        add(w[:-2])
        add(w[:-1])
        undouble(w[:-2])
    if w.endswith("es") and not w.endswith("ies"):
        add(w[:-2])
        add(w[:-1])
    elif w.endswith("s") and not w.endswith("ss") and not w.endswith("ies"):
        add(w[:-1])
    return out


def related(a_key: str, b_key: str) -> bool:
    """True when one key looks like an inflection of the other."""
    if not a_key or not b_key or a_key == b_key:
        return False
    return b_key in lemma_candidates(a_key) or a_key in lemma_candidates(b_key) or (
        bool(set(lemma_candidates(a_key)) & set(lemma_candidates(b_key)))
    )


_TOKEN = re.compile(r"[\w'-]+", re.UNICODE)


def _norm_for_search(value: str) -> str:
    return fold_accents(clean_word(value).casefold()) if value else ""


def sentence_contains(word: str, sentence: str) -> bool:
    """Does the sentence contain the word, or an inflection of it?

    Used only to warn the user ("the sentence doesn't seem to contain this word"),
    never to block a save.
    """
    target = _norm_for_search(word)
    if not target:
        return False
    text = fold_accents(clean_text(sentence).translate(_TRANSLATE).casefold())
    if " " in target or "-" in target or "'" in target:
        return re.sub(r"\s+", " ", target) in re.sub(r"\s+", " ", text)
    for token in _TOKEN.findall(text):
        token = token.strip("'-")
        if not token:
            continue
        if token == target or related(token, target):
            return True
        # A hyphenated compound containing the word: "self-obdurate".
        if "-" in token and target in token.split("-"):
            return True
    return False
