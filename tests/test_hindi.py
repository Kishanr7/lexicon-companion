"""Hindi books: matching Devanagari words, a language for every book, and the upgrade
that makes every existing book English."""

import sqlite3

import pytest

from lexicon_companion.store import MIGRATIONS, Invalid, Store
from lexicon_companion.text import clean_word, fold_key, lemma_candidates, related, sentence_contains, word_key
from tests.conftest import save

NUKTA_PRECOMPOSED = "क़"  # क़ as one code point (as some e-books store it)
NUKTA_COMBINED = "क़"  # क + nukta (as most keyboards type it)


# -- matching ---------------------------------------------------------------------------

def test_nukta_letter_typed_two_ways_is_one_key():
    assert word_key(NUKTA_PRECOMPOSED + "लम") == word_key(NUKTA_COMBINED + "लम")
    assert word_key("ड़") == word_key("ड़")  # ड़ both ways


def test_zero_width_joiners_are_dropped():
    assert word_key("क्‍ष") == word_key("क्ष")
    assert word_key("क्‌ष") == word_key("क्ष")


def test_vowel_signs_are_kept_and_dandas_stripped():
    assert clean_word("किताबें।") == "किताबें"
    assert clean_word("“लड़के”॥") == "लड़के"
    assert clean_word("  पढ़ाई,  ") == "पढ़ाई"
    assert word_key("किताब") != word_key("किताबें")  # same word in another form, never merged


def test_common_hindi_endings_suggest_the_base_form():
    assert "लड़का" in lemma_candidates("लड़के", "hi")
    assert "लड़का" in lemma_candidates("लड़कों", "hi")
    assert "किताब" in lemma_candidates("किताबें", "hi")
    assert "लड़की" in lemma_candidates("लड़कियाँ", "hi")
    assert "पढ़ना" in lemma_candidates("पढ़ता", "hi")
    assert related("लड़के", "लड़का", "hi") and related("लड़कों", "लड़के", "hi")
    assert not related("किताब", "कमल", "hi")
    assert lemma_candidates("लड़के") == []  # English rules don't touch Devanagari


def test_hindi_fold_key_ignores_nukta_and_chandrabindu():
    assert fold_key("ज़रूर", "hi") == fold_key("जरूर", "hi")
    assert fold_key("हैँ", "hi") == fold_key("हैं", "hi")
    assert fold_key("किताब", "hi") != fold_key("कीताब", "hi")  # vowel signs still count


def test_hindi_sentence_contains_word_or_its_form():
    s = "लड़के ने मेज़ पर तीन किताबें रखीं।"
    assert sentence_contains("किताबें", s, "hi")
    assert sentence_contains("किताब", s, "hi")
    assert sentence_contains("लड़का", s, "hi")
    assert sentence_contains("मेज़", s, "hi") and sentence_contains("मेज", s, "hi")
    assert not sentence_contains("कमल", s, "hi")


# -- books and words --------------------------------------------------------------------

@pytest.fixture
def hindi_book(client):
    r = client.post("/api/sources", json={"title": "गोदान", "author": "प्रेमचंद", "language": "hi"})
    assert r.status_code == 201, r.text
    return r.json()


def test_a_book_has_a_language_and_english_is_the_default(client, book, hindi_book):
    assert book["language"] == "en"
    assert hindi_book["language"] == "hi"
    r = client.post("/api/sources", json={"title": "X", "language": "xx"})
    assert r.status_code == 422 and r.json()["field"] == "language"


def test_hindi_word_typed_pasted_and_photographed_is_one_word(client, hindi_book):
    typed = "क़लम"  # keyboard: क + nukta
    pasted = "‍" + NUKTA_PRECOMPOSED + "लम,"  # e-book: precomposed, a stray joiner
    photo = "“क़लम”।"  # OCR: curly quotes and a danda
    for i, form in enumerate((typed, pasted, photo)):
        r = save(client, hindi_book["id"], form, f"उसने {typed} उठाई। {i}", sense={"definition": "pen"})
        assert r["created_word"] is (i == 0)
    words = client.get("/api/words").json()
    assert len(words) == 1 and words[0]["encounter_count"] == 3 and words[0]["language"] == "hi"


def test_same_spelling_in_two_languages_stays_two_words(client, book, hindi_book):
    # An English word printed in a Hindi book belongs to the Hindi book's language.
    a = save(client, book["id"], "computer", "The computer hummed.")
    b = save(client, hindi_book["id"], "computer", "उसका computer नया था।")
    assert a["word"]["id"] != b["word"]["id"]
    assert {a["word"]["language"], b["word"]["language"]} == {"en", "hi"}
    hi_lookup = client.get("/api/lookup", params={"word": "Computer", "language": "hi"}).json()
    assert hi_lookup["existing"]["id"] == b["word"]["id"]
    en_lookup = client.get("/api/lookup", params={"word": "computer"}).json()
    assert en_lookup["existing"]["id"] == a["word"]["id"]


def test_another_hindi_form_is_offered_never_merged(client, book, hindi_book):
    save(client, hindi_book["id"], "लड़का", "एक लड़का आया।")
    r = client.get("/api/lookup", params={"word": "लड़के", "language": "hi"}).json()
    assert r["existing"] is None
    assert [w["headword"] for w in r["similar"]] == ["लड़का"]
    assert client.get("/api/lookup", params={"word": "लड़के"}).json()["similar"] == []  # not in English


def test_unknown_language_in_lookup_is_refused(client):
    r = client.get("/api/lookup", params={"word": "x", "language": "fr"})
    assert r.status_code == 422


def test_changing_a_books_language_moves_its_own_words(client, book, hindi_book):
    late = client.post("/api/sources", json={"title": "कर्मभूमि"}).json()  # saved as English by mistake
    only_here = save(client, late["id"], "पानी", "पानी ठंडा था।")["word"]
    shared = save(client, late["id"], "ok", "ok कहा।")["word"]
    save(client, book["id"], "ok", "It was ok.")
    save(client, hindi_book["id"], "पानी", "पानी बरसा।")  # already a Hindi word: stays apart
    clash = save(client, late["id"], "दिन", "दिन ढला।")["word"]
    r = client.patch(f"/api/sources/{late['id']}", json={"language": "hi"})
    assert r.status_code == 200 and r.json()["language"] == "hi"
    assert client.get(f"/api/words/{shared['id']}").json()["language"] == "en"  # also met in an English book
    assert client.get(f"/api/words/{clash['id']}").json()["language"] == "hi"
    assert client.get(f"/api/words/{only_here['id']}").json()["language"] == "en"  # a Hindi पानी already exists


def test_editing_a_hindi_headword_checks_only_hindi_words(client, book, hindi_book):
    save(client, book["id"], "kamal", "A kamal.")
    w = save(client, hindi_book["id"], "कमल", "कमल खिला।")["word"]
    assert client.patch(f"/api/words/{w['id']}", json={"headword": "kamal"}).status_code == 200


def test_csv_export_has_a_language_column_with_devanagari(client, book, hindi_book):
    save(client, hindi_book["id"], "किताबें", "तीन किताबें, \"नई\" और पुरानी।", sense={"definition": "books"})
    save(client, book["id"], "obdurate", "He was obdurate.")
    text = client.get("/api/export.csv").content.decode("utf-8")
    assert text.startswith("﻿")
    header = text.splitlines()[0]
    assert header.endswith('"language"')
    assert '"किताबें"' in text and '"तीन किताबें, ""नई"" और पुरानी।"' in text
    assert text.count('"hi"\r\n') == 1 and text.count('"en"\r\n') == 1


# -- upgrading an existing database -----------------------------------------------------

def test_upgrade_makes_every_old_book_and_word_english_and_keeps_everything(tmp_path):
    path = tmp_path / "old.sqlite"
    db = sqlite3.connect(path)
    for i, sql in enumerate(MIGRATIONS[:2], start=1):  # a v0.1.8 database
        db.executescript(f"BEGIN; {sql} PRAGMA user_version={i}; COMMIT;")
    ts = "2026-11-01T00:00:00.000000Z"
    db.executescript(f"""
        INSERT INTO sources(id,title,author,created_at,updated_at) VALUES (1,'Middlemarch','Eliot','{ts}','{ts}');
        INSERT INTO sources(id,title,author,created_at,updated_at) VALUES (2,'Emma','Austen','{ts}','{ts}');
        INSERT INTO words(id,key,fold_key,headword,created_at,updated_at) VALUES (7,'obdurate','obdurate','obdurate','{ts}','{ts}');
        INSERT INTO words(id,key,fold_key,headword,created_at,updated_at) VALUES (8,'résumé','resume','résumé','{ts}','{ts}');
        INSERT INTO senses(id,word_id,definition,created_at) VALUES (3,7,'stubborn','{ts}');
        INSERT INTO encounters(word_id,source_id,page,sentence,sense_id,created_at,updated_at) VALUES (7,1,'4','He was obdurate.',3,'{ts}','{ts}');
        INSERT INTO encounters(word_id,source_id,page,sentence,created_at,updated_at) VALUES (7,2,'9','Obdurate still.','{ts}','{ts}');
        INSERT INTO encounters(word_id,source_id,page,sentence,created_at,updated_at) VALUES (8,2,'1','Her résumé.','{ts}','{ts}');
    """)
    db.close()

    store = Store(path)
    assert store.counts() == {"sources": 2, "words": 2, "encounters": 3}
    assert {s["language"] for s in store.list_sources()} == {"en"}
    word = store.get_word(7)
    assert word["language"] == "en" and len(word["encounters"]) == 2
    assert word["encounters"][0]["sense_id"] == 3 and word["senses"][0]["definition"] == "stubborn"
    assert store.find_word("Obdurate")["id"] == 7
    with store.connect() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS)
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    # Foreign keys still work after the rebuild: deleting the word takes its encounters.
    store.delete_word(7)
    assert store.counts()["encounters"] == 1
    Store(path)  # opening again is a no-op
    with pytest.raises(Invalid):
        store.create_source("Y", language="zz")


# -- meanings through the API -------------------------------------------------------------

from pathlib import Path  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402

from lexicon_companion.api import create_app  # noqa: E402
from lexicon_companion.pagereader import PageReader  # noqa: E402
from tests.conftest import FIXTURE_DICT  # noqa: E402
from tests.test_pagereader import KEY, FakeClient  # noqa: E402

HINDI_DICT = Path(__file__).parent / "fixtures" / "hindi.json"


def hindi_client(store, tmp_path, fake=None):
    tmp_path.mkdir(parents=True, exist_ok=True)
    reader = PageReader(tmp_path / "anthropic.key", client_factory=lambda key: fake)
    if fake:
        reader.save_key(KEY)
    return TestClient(create_app(store, f"fixture:{FIXTURE_DICT}", page_reader=reader,
                                 hindi_dictionary=f"fixture:{HINDI_DICT}"))


def test_hindi_lookup_uses_wiktionary_and_caches_by_language(store, tmp_path):
    c = hindi_client(store, tmp_path)
    r = c.get("/api/lookup", params={"word": "किताबें।", "language": "hi", "sentence": "तीन किताबें।"}).json()
    assert r["dictionary"]["status"] == "ok" and r["dictionary"]["matched"] == "किताब"
    assert r["dictionary"]["entries"][0]["senses"][0]["definition"] == "book"
    assert r["word"] == "किताबें" and r["contains_word"] is True
    assert store.cache_get("hi:किताबें", "fixture-hi")["status"] == "ok"
    # The same letters looked up for an English book go to the English dictionary.
    assert c.get("/api/lookup", params={"word": "किताब"}).json()["dictionary"]["status"] == "not_found"


def test_hindi_dictionary_failure_still_saves_with_own_meaning(store, tmp_path):
    c = hindi_client(store, tmp_path)
    b = c.post("/api/sources", json={"title": "गोदान", "language": "hi"}).json()
    r = c.get("/api/lookup", params={"word": "त्रुटि", "language": "hi"}).json()
    assert r["dictionary"]["status"] == "error"
    assert store.cache_get("hi:त्रुटि", "fixture-hi") is None  # errors are never cached
    saved = save(c, b["id"], "त्रुटि", "एक त्रुटि हुई।", sense={"definition": "error", "origin": "user"})
    assert saved["created_word"]
    unknown = c.get("/api/lookup", params={"word": "अनजाना", "language": "hi"}).json()
    assert unknown["dictionary"]["status"] == "not_found"


def test_ai_meaning_endpoint_off_works_and_fails_cleanly(store, tmp_path, monkeypatch):
    monkeypatch.delenv("LEXICON_ANTHROPIC_KEY", raising=False)
    body = {"word": "ज़िद्दी", "sentence": "वह बहुत ज़िद्दी था।", "language": "hi"}
    off = hindi_client(store, tmp_path)
    assert off.post("/api/ai-meaning", json=body).status_code == 409

    c = hindi_client(store, tmp_path / "on", FakeClient(reply="adjective | stubborn, refusing to change"))
    r = c.post("/api/ai-meaning", json=body)
    assert r.status_code == 200
    assert r.json()["sense"] == {"part_of_speech": "adjective", "definition": "stubborn, refusing to change",
                                 "example": "", "origin": "ai"}
    b = c.post("/api/sources", json={"title": "गोदान", "language": "hi"}).json()
    saved = save(c, b["id"], body["word"], body["sentence"], sense=r.json()["sense"])
    assert c.get(f"/api/words/{saved['word']['id']}").json()["senses"][0]["origin"] == "ai"

    assert c.post("/api/ai-meaning", json={**body, "sentence": " "}).status_code == 422
    assert c.post("/api/ai-meaning", json={**body, "language": "fr"}).status_code == 422
    failing = hindi_client(store, tmp_path / "fail", FakeClient(stop="refusal"))
    r = failing.post("/api/ai-meaning", json=body)
    assert r.status_code == 502 and "declined" in r.json()["error"]
