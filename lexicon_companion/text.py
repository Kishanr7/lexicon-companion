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

# Languages a book can be in. Meanings are always in English.
LANGUAGES = {"en": "English", "hi": "Hindi", "ur": "Urdu"}


def _is_word_char(c: str) -> bool:
    # Letters, digits and combining marks: Devanagari vowel signs (ा ि ें) are marks,
    # so a plain \w test would cut them off the end of a Hindi word.
    return c == "_" or unicodedata.category(c)[0] in "LNM"


def _strip_edges(value: str) -> str:
    """Strip punctuation (including the danda । ॥) from both ends of a word."""
    start, end = 0, len(value)
    while start < end and not _is_word_char(value[start]):
        start += 1
    while end > start and not _is_word_char(value[end - 1]):
        end -= 1
    return value[start:end]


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
    # Removing a zero-width joiner can leave letters that compose: normalise again.
    # NFC also writes every nukta letter one way (क़ U+0958 becomes क + ़).
    value = unicodedata.normalize("NFC", value)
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
    value = _strip_edges(value)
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


_NUKTA = "\u093c"


def fold_key(value: str | None, language: str = "en") -> str:
    """A looser key, used only to suggest "same word?", never to merge.

    English drops accents. Hindi keeps its vowel signs (they change the word) but drops
    the nukta and reads a chandrabindu as an anusvara, the two common spelling variations.
    """
    if language == "hi":
        return word_key(value).replace(_NUKTA, "").replace("\u0901", "\u0902")
    return fold_accents(word_key(value))


# Common Hindi endings and the base forms they come from, longest first:
# किताबें -> किताब, लड़के / लड़कों -> लड़का, लड़कियाँ -> लड़की, अच्छी -> अच्छा, पढ़ता -> पढ़ना.
_HINDI_ENDINGS: list[tuple[str, tuple[str, ...]]] = [
    ("ियाँ", ("ी",)), ("ियां", ("ी",)), ("ियों", ("ी",)),
    ("ाएँ", ("ा",)), ("ाएं", ("ा",)), ("ाओं", ("ा",)),
    ("ुओं", ("ु",)), ("ूओं", ("ू",)),
    ("एँ", ("",)), ("एं", ("",)),
    ("ें", ("",)), ("ों", ("", "ा")), ("ते", ("ना",)), ("ती", ("ना", "")), ("ता", ("ना", "")),
    ("े", ("ा", "")), ("ी", ("ा",)),
]


_URDU_ENDINGS = [("یں", ("",)), ("وں", ("", "ا")), ("یاں", ("ی",)), ("یوں", ("ی",)), ("ے", ("ا",))]


def _suffix_lemmas(w: str, endings) -> list[str]:
    out: list[str] = []
    if not w or " " in w or len(w) < 3:
        return out
    for ending, bases in endings:
        if w.endswith(ending) and len(w) - len(ending) >= 2:
            stem = w[: -len(ending)]
            for b in bases:
                c = stem + b
                if c != w and c not in out:
                    out.append(c)
    return out


_VOWELS = set("aeiou")


def lemma_candidates(key: str, language: str = "en") -> list[str]:
    """Likely base forms of an inflected English word, most likely first.

    Simple suffix rules, no dictionary: ``ameliorated`` -> ``ameliorate``,
    ``obdurately`` -> ``obdurate``, ``stopped`` -> ``stop``, ``studies`` -> ``study``.
    Candidates are only ever *suggestions* shown to the user, so a wrong guess is
    harmless. Phrases and very short words get none. Hindi has its own endings.
    """
    if language == "hi":
        return _suffix_lemmas(key, _HINDI_ENDINGS)
    if language == "ur":
        return _suffix_lemmas(key, _URDU_ENDINGS)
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


def recall_forms(forms: list[str], language: str) -> list[str]:
    """Supply the same accepted spellings for grading on the server and offline."""
    keys = {fold_key(form, language) for form in forms if form}
    bases = keys | {base for key in keys for base in lemma_candidates(key, language)}
    candidates = set(bases)
    for base in bases:
        if " " in base:
            continue
        if language in ("hi", "ur"):
            endings = _HINDI_ENDINGS if language == "hi" else _URDU_ENDINGS
            for ending, replacements in endings:
                for suffix in replacements:
                    if base.endswith(suffix):
                        stem = base[:-len(suffix)] if suffix else base
                        candidates.add(stem + ending)
        elif base:
            for stem in {base, base[:-1], base + base[-1]}:
                candidates.update(stem + suffix for suffix in
                                  ("s", "es", "ies", "ied", "ed", "ing", "er", "est", "ly", "ily", "ally"))
    return sorted(k for k in candidates if k in keys or any(related(k, key, language) for key in keys))


def related(a_key: str, b_key: str, language: str = "en") -> bool:
    """True when one key looks like an inflection of the other."""
    if not a_key or not b_key or a_key == b_key:
        return False
    a, b = lemma_candidates(a_key, language), lemma_candidates(b_key, language)
    return b_key in a or a_key in b or bool(set(a) & set(b))


# A word in running text: letters, digits, combining marks (Latin accents, Devanagari
# vowel signs) but not the danda । ॥ (U+0964, U+0965).
_TOKEN = re.compile(r"[\w\u0300-\u036f\u0900-\u0963\u0966-\u097f'-]+", re.UNICODE)


def _norm_for_search(value: str) -> str:
    return fold_accents(clean_word(value).casefold()) if value else ""


def sentence_contains(word: str, sentence: str, language: str = "en") -> bool:
    """Does the sentence contain the word, or an inflection of it?

    Used only to warn the user ("the sentence doesn't seem to contain this word"),
    never to block a save.
    """
    if language == "hi":
        target = fold_key(word, "hi")
        if not target:
            return False
        text = fold_key(clean_text(sentence), "hi")
        if " " in target:
            return target in text
        return any(t == target or related(t, target, "hi") for t in _TOKEN.findall(text))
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
