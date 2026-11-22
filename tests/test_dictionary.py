import httpx
import pytest

from lexicon_companion.dictionary import (
    FixtureDictionary, FreeDictionary, Lookup, NoDictionary, lookup_with_inflections, make_provider, parse_free_dictionary,
)
from pathlib import Path

FIXTURE_DICT = Path(__file__).parent / "fixtures" / "dictionary.json"


def fake(handler):
    return FreeDictionary(client=httpx.Client(transport=httpx.MockTransport(handler)))


def test_parse_keeps_part_of_speech_pronunciation_and_every_sense():
    payload = [{"word": "set", "phonetics": [{"text": "/sɛt/"}, {"audio": "https://x/set.mp3"}],
                "meanings": [{"partOfSpeech": "verb", "definitions": [{"definition": "a"}, {"definition": "b", "example": "ex"}]},
                             {"partOfSpeech": "noun", "definitions": [{"definition": "c"}]}]}]
    [entry] = parse_free_dictionary(payload)
    assert entry.phonetic == "/sɛt/" and entry.audio_url == "https://x/set.mp3"
    assert [(s.part_of_speech, s.definition, s.example) for s in entry.senses] == [
        ("verb", "a", ""), ("verb", "b", "ex"), ("noun", "c", "")]


def test_parse_ignores_malformed_data():
    assert parse_free_dictionary({"title": "No Definitions Found"}) == []
    assert parse_free_dictionary([None, "x", {"meanings": [None, {"definitions": [{}]}]}]) == []


def test_free_dictionary_statuses():
    ok = [{"word": "ad hoc", "meanings": [{"partOfSpeech": "adjective", "definitions": [{"definition": "for this"}]}]}]
    seen = []

    def handler(request):
        seen.append(request.url.raw_path.decode())
        return httpx.Response(200, json=ok)

    assert fake(handler).fetch("ad hoc").status == "ok"
    assert seen == ["/api/v2/entries/en/ad%20hoc"]  # phrases are URL-encoded; nothing else is sent
    assert fake(lambda r: httpx.Response(404, json={})).fetch("zzz").status == "not_found"
    assert fake(lambda r: httpx.Response(500)).fetch("x").status == "error"
    assert fake(lambda r: httpx.Response(200, text="<html>")).fetch("x").status == "error"
    assert fake(lambda r: httpx.Response(200, json=[])).fetch("x").status == "not_found"


def test_free_dictionary_network_failure_and_timeout_are_errors():
    def boom(request):
        raise httpx.ConnectError("down")

    def slow(request):
        raise httpx.ReadTimeout("slow")

    assert fake(boom).fetch("x").status == "error"
    r = fake(slow).fetch("x")
    assert r.status == "error" and "ReadTimeout" in r.message


def test_inflection_fallback_finds_base_form():
    d = FixtureDictionary(FIXTURE_DICT)
    r = lookup_with_inflections(d, "ameliorated")
    assert r.status == "ok" and r.matched == "ameliorate"
    assert lookup_with_inflections(d, "obdurate").matched == "obdurate"
    assert lookup_with_inflections(d, "zzzqqq").status == "not_found"
    assert lookup_with_inflections(d, "flaky").status == "error"


def test_lookup_round_trips_through_dict():
    r = lookup_with_inflections(FixtureDictionary(FIXTURE_DICT), "obdurate")
    assert Lookup.from_dict(r.to_dict()) == r


def test_make_provider():
    assert isinstance(make_provider("off"), NoDictionary)
    assert make_provider("off").fetch("x").status == "off"
    assert isinstance(make_provider("free"), FreeDictionary)
    with pytest.raises(ValueError, match="Unknown"):
        make_provider("nope")


# Bug (bug bash): "obdurate" showed the pronunciation "/-ət/", a suffix fragment the
# Free Dictionary API lists first, instead of the whole word's pronunciation.
def test_suffix_fragment_pronunciations_are_skipped():
    payload = [{"word": "obdurate", "phonetic": "/-ət/",
                "phonetics": [{"text": "/-ət/"}, {"text": "/ˈɒbdjʊɹət/"}],
                "meanings": [{"partOfSpeech": "adjective", "definitions": [{"definition": "stubborn"}]}]}]
    assert parse_free_dictionary(payload)[0].phonetic == "/ˈɒbdjʊɹət/"
    only_fragment = [{**payload[0], "phonetics": [{"text": "/-ət/"}]}]
    assert parse_free_dictionary(only_fragment)[0].phonetic == ""


# Issue #9: Wiktionary lists many inflections on their own ("simple past tense and past
# participle of mollify"), so the base-form fallback never ran and they were saved apart.
def test_inflection_with_its_own_entry_is_saved_under_the_base_word():
    d = FixtureDictionary(FIXTURE_DICT)
    r = lookup_with_inflections(d, "mollified")
    assert r.status == "ok" and r.matched == "mollify" and r.entries[0].headword == "mollify"
    assert lookup_with_inflections(d, "Mollified,").matched == "mollify"
    assert lookup_with_inflections(d, "obdurately").matched == "obdurate"


def test_genuinely_different_words_are_not_folded_into_another():
    d = FixtureDictionary(FIXTURE_DICT)
    # "found" points at "find", which no suffix rule links to it
    assert lookup_with_inflections(d, "found").matched == "found"
    # "building" is also a noun of its own
    assert lookup_with_inflections(d, "building").matched == "building"
