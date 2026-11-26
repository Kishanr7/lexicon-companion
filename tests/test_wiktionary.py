"""Hindi meanings: Wiktionary in free mode, Claude in AI mode, and every way they fail."""

import anthropic
import httpx
import pytest

from lexicon_companion.dictionary import Wiktionary, lookup_with_inflections, parse_wiktionary
from lexicon_companion.pagereader import PageReader, PageReaderError
from tests.test_pagereader import KEY, FakeClient

KITAB = {"hi": [{"partOfSpeech": "Noun", "language": "Hindi", "definitions": [
    {"definition": "<a href=\"/wiki/book\">book</a>", "examples": ["<b>किताब</b> पढ़ो"]},
    {"definition": "", "examples": []}]}],
    "ur": [{"partOfSpeech": "Noun", "definitions": [{"definition": "book (Urdu)"}]}]}
KITABEN = {"hi": [{"partOfSpeech": "Noun", "definitions": [
    {"definition": "<span>plural of <a>किताब</a> (kitāb)</span>"}]}]}


def wiktionary(handler):
    return Wiktionary("hi", client=httpx.Client(transport=httpx.MockTransport(handler)))


def by_word(pages: dict):
    def handler(request: httpx.Request):
        word = request.url.path.rsplit("/", 1)[-1]
        from urllib.parse import unquote
        page = pages.get(unquote(word))
        return httpx.Response(200, json=page) if page else httpx.Response(404, json={})
    return handler


def test_parse_keeps_only_the_hindi_section_as_plain_text():
    [entry] = parse_wiktionary(KITAB, "hi", "किताब")
    assert [(s.part_of_speech, s.definition, s.example) for s in entry.senses] == [("noun", "book", "किताब पढ़ो")]
    assert parse_wiktionary({"en": []}, "hi", "x") == [] and parse_wiktionary(["junk"], "hi", "x") == []


def test_lookup_finds_the_word_and_uses_the_base_of_a_plural():
    w = wiktionary(by_word({"किताब": KITAB, "किताबें": KITABEN}))
    r = lookup_with_inflections(w, "किताब", "hi")
    assert r.status == "ok" and r.entries[0].senses[0].definition == "book"
    r = lookup_with_inflections(w, "किताबें", "hi")
    assert r.status == "ok" and r.matched == "किताब"


def test_unknown_word_tries_common_endings_then_reports_not_found():
    w = wiktionary(by_word({"किताब": KITAB}))
    assert lookup_with_inflections(w, "किताबों", "hi").matched == "किताब"
    assert lookup_with_inflections(w, "झझझझ", "hi").status == "not_found"


@pytest.mark.parametrize("error", [httpx.ConnectError("down"), httpx.ReadTimeout("slow")])
def test_network_failure_or_slow_reply_is_an_error_not_a_crash(error):
    def handler(request):
        raise error
    r = lookup_with_inflections(wiktionary(handler), "किताब", "hi")
    assert r.status == "error" and "Wiktionary could not be reached" in r.message


def test_bad_replies_are_errors():
    assert wiktionary(lambda r: httpx.Response(500)).fetch("x").status == "error"
    assert wiktionary(lambda r: httpx.Response(200, content=b"<html>")).fetch("x").status == "error"


# -- AI meanings ---------------------------------------------------------------------------

def reader(tmp_path, fake):
    r = PageReader(tmp_path / "anthropic.key", client_factory=lambda key: fake)
    r.save_key(KEY)
    return r


def test_ai_meaning_sends_word_and_sentence_at_minimum_cost(tmp_path):
    fake = FakeClient(reply="Noun | a written or printed book")
    sense = reader(tmp_path, fake).meaning("किताबें", "तीन किताबें रखीं।", "hi")
    assert sense == {"part_of_speech": "noun", "definition": "a written or printed book", "example": ""}
    [call] = fake.calls
    assert call["model"] == "claude-haiku-5-5"
    assert call["thinking"] == {"type": "disabled"} and call["output_config"] == {"effort": "low"}
    assert call["max_tokens"] <= 200
    prompt = call["messages"][0]["content"][0]["text"]
    assert "Hindi" in prompt and "किताबें" in prompt and "तीन किताबें रखीं।" in prompt


def test_ai_meaning_without_a_separator_is_kept_as_the_meaning(tmp_path):
    assert reader(tmp_path, FakeClient(reply="books\n")).meaning("x", "y", "hi")["definition"] == "books"


def test_ai_meaning_off_or_failing_raises_a_readable_error(tmp_path, monkeypatch):
    monkeypatch.delenv("LEXICON_ANTHROPIC_KEY", raising=False)
    with pytest.raises(PageReaderError, match="off"):
        PageReader(tmp_path / "none.key").meaning("x", "y", "hi")
    request = httpx.Request("POST", "https://api.anthropic.com")
    with pytest.raises(PageReaderError, match="Couldn't reach the AI meaning"):
        reader(tmp_path, FakeClient(error=anthropic.APIConnectionError(request=request))).meaning("x", "y", "hi")
    with pytest.raises(PageReaderError, match="no meaning"):
        reader(tmp_path, FakeClient(reply="  ")).meaning("x", "y", "hi")
    with pytest.raises(PageReaderError, match="declined"):
        reader(tmp_path, FakeClient(stop="refusal")).meaning("x", "y", "hi")
