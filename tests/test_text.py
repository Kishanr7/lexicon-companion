import pytest

from lexicon_companion.text import (
    clean_text, clean_word, fold_key, lemma_candidates, related, sentence_contains, word_key,
)


@pytest.mark.parametrize("raw", ["Obdurate", "obdurate", " obdurate ", '"Obdurate,"', "obdurate.", "“obdurate”",
                                 "OBDURATE!", "(obdurate)"])
def test_same_word_in_different_forms_shares_a_key(raw):
    assert word_key(raw) == "obdurate"


def test_display_form_keeps_capitals_and_accents():
    assert clean_word("  “Raison d’être,” ") == "Raison d'être"
    assert word_key("Raison d’être") == "raison d'être"


def test_accents_matter_for_identity_but_not_for_suggestions():
    assert word_key("résumé") != word_key("resume")
    assert fold_key("résumé") == fold_key("resume") == "resume"


def test_decomposed_accents_match_composed():
    assert word_key("résumé") == word_key("résumé")


@pytest.mark.parametrize("raw,expected", [
    ("well‑known", "well-known"),      # non-breaking hyphen from e-books
    ("well - known", "well-known"),
    ("ad hoc", "ad hoc"),              # non-breaking space
    ("ob­durate", "obdurate"),         # soft hyphen
    ("﻿obdurate​", "obdurate"),   # BOM and zero-width space
    ("ad   hoc", "ad hoc"),
])
def test_ebook_and_ocr_artifacts_are_cleaned(raw, expected):
    assert clean_word(raw) == expected


def test_clean_text_collapses_whitespace_and_keeps_curly_quotes():
    assert clean_text("  She said,\n“No.”\t Then left. ") == "She said, “No.” Then left."
    assert clean_text(None) == ""


def test_punctuation_only_is_empty():
    assert word_key("…") == ""
    assert word_key("  ") == ""


@pytest.mark.parametrize("inflected,base", [
    ("ameliorated", "ameliorate"), ("ameliorates", "ameliorate"), ("ameliorating", "ameliorate"),
    ("obdurately", "obdurate"), ("stopped", "stop"), ("studies", "study"), ("happily", "happy"),
    ("walked", "walk"), ("boxes", "box"), ("bigger", "big"), ("basically", "basic"),
])
def test_lemma_candidates_include_base_form(inflected, base):
    assert base in lemma_candidates(inflected)


def test_lemma_candidates_skip_phrases_and_short_words():
    assert lemma_candidates("ad hoc") == []
    assert lemma_candidates("is") == []
    assert lemma_candidates("") == []


def test_related():
    assert related("ameliorated", "ameliorate")
    assert related("obdurate", "obdurately")
    assert not related("obdurate", "obdurate")
    assert not related("cat", "dog")


@pytest.mark.parametrize("word,sentence,expected", [
    ("obdurate", "He remained Obdurate to the end.", True),
    ("ameliorate", "Nothing ameliorated her mood.", True),
    ("raison d'être", "It was her raison d’être.", True),
    ("well-known", "A well‑known fact.", True),
    ("resume", "She sent her résumé.", True),
    ("obdurate", "He remained stubborn.", False),
    ("", "anything", False),
])
def test_sentence_contains(word, sentence, expected):
    assert sentence_contains(word, sentence) is expected
