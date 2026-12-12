"""Integration tests: every v0.1 user story, from HTTP request to stored data, plus failure paths."""

import re
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lexicon_companion.api import create_app
from tests.conftest import save

S1 = "Despite every plea, the old man remained obdurate."


# -- Story: set the current book and switch between books -------------------------------

def test_fresh_install_has_no_book_and_empty_lists(client):
    assert client.get("/api/current-source").json() == {"source": None}
    assert client.get("/api/sources").json() == []
    assert client.get("/api/words").json() == []
    assert client.get("/api/recent").json() == []
    h = client.get("/api/health").json()
    assert h["ok"] and h["words"] == h["encounters"] == h["sources"] == 0
    assert client.get("/api/export.csv").text.startswith("﻿\"word\"")


def test_set_and_switch_books(client):
    a = client.post("/api/sources", json={"title": "Middlemarch", "author": "George Eliot"}).json()
    b = client.post("/api/sources", json={"title": "Dune"}).json()
    assert client.put("/api/current-source", json={"source_id": a["id"]}).json()["source"]["title"] == "Middlemarch"
    assert client.put("/api/current-source", json={"source_id": b["id"]}).json()["source"]["title"] == "Dune"
    assert client.get("/api/current-source").json()["source"]["id"] == b["id"]


def test_book_needs_a_title_and_duplicates_are_refused(client):
    r = client.post("/api/sources", json={"title": "   ", "author": "X"})
    assert r.status_code == 422 and r.json()["field"] == "title"
    assert client.post("/api/sources", json={}).status_code == 422
    client.post("/api/sources", json={"title": "Dune", "author": "Frank Herbert"})
    r = client.post("/api/sources", json={"title": "dune", "author": "frank herbert"})
    assert r.status_code == 409 and r.json()["source_id"]


def test_setting_a_missing_book_fails_cleanly(client):
    assert client.put("/api/current-source", json={"source_id": 999}).status_code == 404


def test_current_book_remembers_last_page(client, book):
    save(client, book["id"], "obdurate", S1, page="41")
    assert client.get("/api/current-source").json()["source"]["last_page"] == "41"


# -- Story: save a word with page and sentence ---------------------------------------------

def test_save_word_with_dictionary_meaning(client, book):
    look = client.get("/api/lookup", params={"word": "Obdurate", "sentence": S1}).json()
    assert look["existing"] is None and look["contains_word"] is True
    d = look["dictionary"]
    assert d["status"] == "ok" and d["entries"][0]["phonetic"] == "/ˈɒbdjʊrət/"
    chosen = d["entries"][0]["senses"][1]
    r = client.post("/api/encounters", json={"word": "Obdurate", "page": "41", "sentence": S1, "source_id": book["id"],
                                             "sense": chosen, "phonetic": d["entries"][0]["phonetic"]})
    assert r.status_code == 201
    body = r.json()
    assert body["created_word"] and body["previous_encounters"] == []
    word = client.get(f"/api/words/{body['word']['id']}").json()
    assert word["headword"] == "Obdurate" and word["phonetic"]
    [enc] = word["encounters"]
    assert enc["sentence"] == S1 and enc["page"] == "41" and enc["source_title"] == "Middlemarch"
    [sense] = word["senses"]
    assert sense["definition"] == chosen["definition"] and sense["part_of_speech"] == "adjective"
    assert enc["sense_id"] == sense["id"]


def test_word_unknown_to_dictionary_saved_with_own_meaning(client, book):
    look = client.get("/api/lookup", params={"word": "snollygoster"}).json()
    assert look["dictionary"]["status"] == "not_found"
    body = save(client, book["id"], "snollygoster", "He was a snollygoster.",
                sense={"definition": "A shrewd, unprincipled person", "origin": "user"})
    w = client.get(f"/api/words/{body['word']['id']}").json()
    assert w["senses"][0]["origin"] == "user"


def test_dictionary_failure_still_lets_the_user_save(client, book):
    look = client.get("/api/lookup", params={"word": "flaky"}).json()
    assert look["dictionary"]["status"] == "error" and look["dictionary"]["message"]
    save(client, book["id"], "flaky", "The flaky pastry.", sense={"definition": "breaking into flakes", "origin": "user"})
    # errors are not cached: the next lookup asks the dictionary again
    assert client.get("/api/lookup", params={"word": "flaky"}).json()["dictionary"]["status"] == "error"


def test_save_without_meaning_then_add_it_later(client, book):
    body = save(client, book["id"], "laconic", "A laconic reply.")
    wid = body["word"]["id"]
    assert body["encounter"]["sense_id"] is None
    assert client.get("/api/words").json()[0]["meaning"] is None
    s = client.post(f"/api/words/{wid}/senses", json={"definition": "Using few words", "origin": "user"}).json()
    client.patch(f"/api/encounters/{body['encounter']['id']}", json={"sense": {"sense_id": s["id"]}})
    assert client.get("/api/words").json()[0]["meaning"] == "Using few words"


def test_slow_dictionary_is_cached_after_first_lookup(client, book):
    import time
    t = time.perf_counter()
    assert client.get("/api/lookup", params={"word": "sluggish"}).json()["dictionary"]["status"] == "not_found"
    assert time.perf_counter() - t >= 1.5
    t = time.perf_counter()
    client.get("/api/lookup", params={"word": "sluggish"})
    assert time.perf_counter() - t < 0.5


@pytest.mark.parametrize("payload,field", [
    ({"word": "", "sentence": S1}, "word"),
    ({"word": "   ", "sentence": S1}, "word"),
    ({"word": "…", "sentence": S1}, "word"),
    ({"word": "obdurate", "sentence": ""}, "sentence"),
    ({"word": "obdurate", "sentence": "  \n "}, "sentence"),
    ({"word": "obdurate"}, "sentence"),
    ({"word": "x" * 101, "sentence": S1}, "word"),
    ({"word": "obdurate", "sentence": "y" * 2001}, "sentence"),
    ({"word": "obdurate", "sentence": S1, "page": "1" * 21}, "page"),
    ({"word": "obdurate", "sentence": S1, "sense": {"definition": "   "}}, ""),
])
def test_missing_or_bad_fields_are_rejected_without_saving(client, book, payload, field):
    r = client.post("/api/encounters", json={"source_id": book["id"], **payload})
    assert r.status_code == 422, r.text
    if field:
        assert r.json()["field"] == field
    assert client.get("/api/health").json()["encounters"] == 0


def test_save_needs_an_existing_book(client):
    r = client.post("/api/encounters", json={"word": "obdurate", "sentence": S1})
    assert r.status_code == 422 and r.json()["field"] == "source_id"
    assert client.post("/api/encounters", json={"word": "obdurate", "sentence": S1, "source_id": 42}).status_code == 404


def test_page_is_optional_and_may_be_roman_or_a_range(client, book):
    for p in ["", "xii", "45–46", 7]:
        assert save(client, book["id"], "laconic", "A laconic reply.", page=p)["encounter"]["page"] == str(p)


def test_very_long_sentence_is_kept_whole(client, book):
    long = ("word " * 390) + "obdurate."
    assert len(long) < 2000
    body = save(client, book["id"], "obdurate", long)
    assert client.get(f"/api/words/{body['word']['id']}").json()["encounters"][0]["sentence"] == long.strip()


def test_sentence_without_the_word_is_saved_with_a_warning(client, book):
    look = client.get("/api/lookup", params={"word": "obdurate", "sentence": "He was stubborn."}).json()
    assert look["contains_word"] is False
    body = save(client, book["id"], "obdurate", "He was stubborn.")
    assert body["contains_word"] is False
    assert client.get(f"/api/words/{body['word']['id']}").json()["encounters"][0]["contains_word"] is False


def test_curly_quotes_dashes_and_invisible_characters_from_ebooks(client, book):
    sentence = "“It’s her raison d’être,” she said—quietly.  "
    body = save(client, book["id"], "“raison d’être,”", sentence)
    assert body["word"]["headword"] == "raison d'être"
    assert body["encounter"]["sentence"] == sentence.replace(" ", " ").strip().replace("  ", " ")
    assert body["contains_word"] is True
    assert save(client, book["id"], "Raison d'être", sentence)["created_word"] is False


def test_phrases_hyphenated_and_accented_words(client, book):
    for w, s in [("ad hoc", "An ad hoc committee."), ("well‑known", "A well-known fact."),
                 ("résumé", "Her résumé was long.")]:
        look = client.get("/api/lookup", params={"word": w}).json()
        assert look["dictionary"]["status"] == "ok", w
        save(client, book["id"], w, s)
    assert {w["headword"] for w in client.get("/api/words").json()} == {"ad hoc", "well-known", "résumé"}
    assert client.get("/api/lookup", params={"word": "resume"}).json()["similar"][0]["headword"] == "résumé"


def test_many_meanings_are_all_returned(client):
    d = client.get("/api/lookup", params={"word": "set"}).json()["dictionary"]
    assert sum(len(e["senses"]) for e in d["entries"]) == 12


# -- Story: saving a known word adds an encounter, not a duplicate ------------------------------

@pytest.mark.parametrize("second", ["obdurate", "OBDURATE", " Obdurate. ", "“obdurate”"])
def test_same_word_in_another_form_becomes_a_new_encounter(client, book, second):
    first = save(client, book["id"], "Obdurate", S1, page="41")
    look = client.get("/api/lookup", params={"word": second}).json()
    assert look["existing"]["id"] == first["word"]["id"]
    assert look["existing"]["encounters"][0]["page"] == "41"
    body = save(client, book["id"], second, "She was obdurate about it.", page="99")
    assert not body["created_word"]
    assert body["word"]["id"] == first["word"]["id"]
    assert [p["page"] for p in body["previous_encounters"]] == ["41"]
    assert len(client.get("/api/words").json()) == 1


def test_inflected_form_is_suggested_and_can_be_linked(client, book):
    base = save(client, book["id"], "ameliorate", "Nothing could ameliorate it.")
    look = client.get("/api/lookup", params={"word": "ameliorated"}).json()
    assert look["existing"] is None
    assert look["similar"] == [{"id": base["word"]["id"], "headword": "ameliorate"}]
    body = save(client, book["id"], "ameliorated", "Rest ameliorated his mood.", word_id=base["word"]["id"])
    assert body["word"]["id"] == base["word"]["id"]
    assert body["encounter"]["surface_form"] == "ameliorated"


def test_reverse_inflection_is_suggested(client, book):
    save(client, book["id"], "obdurately", "He obdurately refused.")
    assert client.get("/api/lookup", params={"word": "obdurate"}).json()["similar"][0]["headword"] == "obdurately"


def test_new_inflected_word_can_be_saved_under_its_base_form(client, book):
    look = client.get("/api/lookup", params={"word": "ameliorated"}).json()
    assert look["dictionary"]["matched"] == "ameliorate"
    body = save(client, book["id"], "ameliorated", "Rest ameliorated his mood.", headword="ameliorate")
    assert body["word"]["headword"] == "ameliorate" and body["encounter"]["surface_form"] == "ameliorated"
    assert client.get("/api/lookup", params={"word": "ameliorate"}).json()["existing"]["id"] == body["word"]["id"]


def test_inflection_listed_by_the_dictionary_becomes_an_encounter_of_the_base(client, book):
    # Issue #9: "obdurately" has its own dictionary entry but belongs under "obdurate".
    base = save(client, book["id"], "obdurate", S1)
    look = client.get("/api/lookup", params={"word": "Obdurately"}).json()
    assert look["dictionary"]["matched"] == "obdurate"
    assert look["similar"] == [{"id": base["word"]["id"], "headword": "obdurate"}]
    body = save(client, book["id"], "obdurately", "He obdurately refused.", word_id=base["word"]["id"])
    assert body["word"]["id"] == base["word"]["id"] and body["encounter"]["surface_form"] == "obdurately"


def test_previously_chosen_meaning_can_be_reused(client, book):
    first = save(client, book["id"], "obdurate", S1, sense={"definition": "stubborn", "part_of_speech": "adjective"})
    sid = first["encounter"]["sense_id"]
    second = save(client, book["id"], "obdurate", "Still obdurate.", sense={"sense_id": sid})
    assert second["encounter"]["sense_id"] == sid
    # picking the same dictionary meaning twice does not duplicate it
    save(client, book["id"], "obdurate", "Obdurate again.", sense={"definition": "stubborn", "part_of_speech": "adjective"})
    assert len(client.get(f"/api/words/{first['word']['id']}").json()["senses"]) == 1


def test_sense_of_another_word_is_refused(client, book):
    a = save(client, book["id"], "obdurate", S1, sense={"definition": "stubborn"})
    r = client.post("/api/encounters", json={"word": "laconic", "sentence": "A laconic man.", "source_id": book["id"],
                                             "sense": {"sense_id": a["encounter"]["sense_id"]}})
    assert r.status_code == 422
    assert client.get("/api/lookup", params={"word": "laconic"}).json()["existing"] is None  # nothing half-saved


def test_same_word_in_different_books(client, book):
    other = client.post("/api/sources", json={"title": "Dune"}).json()
    save(client, book["id"], "obdurate", S1)
    body = save(client, other["id"], "obdurate", "The obdurate desert.")
    assert body["previous_encounters"][0]["source_title"] == "Middlemarch"
    [w] = client.get("/api/words").json()
    assert w["encounter_count"] == 2 and w["source_count"] == 2


# -- Story: rapid repeated submissions ----------------------------------------------------------

def test_double_tap_with_same_client_id_saves_once(client, book):
    payload = {"word": "obdurate", "sentence": S1, "source_id": book["id"], "client_id": "abc123"}
    r1 = client.post("/api/encounters", json=payload)
    r2 = client.post("/api/encounters", json=payload)
    assert r1.status_code == 201 and r2.status_code == 200 and r2.json()["repeated"]
    assert r1.json()["encounter"]["id"] == r2.json()["encounter"]["id"]
    assert client.get("/api/health").json()["encounters"] == 1


def test_concurrent_submissions_save_once(store, book):
    app = create_app(store, "off")
    payload = {"word": "obdurate", "sentence": S1, "source_id": book["id"], "client_id": "same-tap"}
    codes = []

    def post():
        with TestClient(app) as c:
            codes.append(c.post("/api/encounters", json=payload).status_code)

    threads = [threading.Thread(target=post) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert store.counts()["encounters"] == 1
    assert sorted(codes).count(201) == 1 and all(c in (200, 201) for c in codes)


# -- Story: open a word / open a book -------------------------------------------------------------

def test_word_page_shows_every_sentence_book_and_meaning(client, book):
    other = client.post("/api/sources", json={"title": "Dune"}).json()
    save(client, book["id"], "obdurate", S1, page="41", sense={"definition": "stubborn"})
    save(client, other["id"], "obdurate", "The obdurate desert.", page="7", sense={"definition": "unmoved"})
    wid = client.get("/api/words").json()[0]["id"]
    w = client.get(f"/api/words/{wid}").json()
    assert [(e["source_title"], e["page"]) for e in w["encounters"]] == [("Middlemarch", "41"), ("Dune", "7")]
    assert {s["definition"] for s in w["senses"]} == {"stubborn", "unmoved"}


def test_book_page_lists_its_words(client, book):
    other = client.post("/api/sources", json={"title": "Dune"}).json()
    save(client, book["id"], "obdurate", S1)
    save(client, book["id"], "laconic", "A laconic reply.")
    save(client, other["id"], "ad hoc", "An ad hoc plan.")
    b = client.get(f"/api/sources/{book['id']}").json()
    assert {e["headword"] for e in b["encounters"]} == {"obdurate", "laconic"} and b["word_count"] == 2
    assert {w["headword"] for w in client.get("/api/words", params={"source_id": other["id"]}).json()} == {"ad hoc"}
    books = {s["title"]: s for s in client.get("/api/sources").json()}
    assert books["Middlemarch"]["word_count"] == 2 and books["Dune"]["word_count"] == 1


def test_word_search_and_sorting(client, book):
    for w in ["obdurate", "laconic", "résumé"]:
        save(client, book["id"], w, f"A {w} thing.")
    save(client, book["id"], "laconic", "Laconic again.")
    assert [w["headword"] for w in client.get("/api/words", params={"q": "LAC"}).json()] == ["laconic"]
    assert [w["headword"] for w in client.get("/api/words", params={"q": "resu"}).json()] == ["résumé"]
    assert client.get("/api/words", params={"q": "%"}).json() == []
    assert [w["headword"] for w in client.get("/api/words", params={"sort": "alpha"}).json()] == ["laconic", "obdurate", "résumé"]
    assert client.get("/api/words", params={"sort": "count"}).json()[0]["headword"] == "laconic"
    assert client.get("/api/words", params={"sort": "bogus"}).status_code == 422


def test_missing_things_are_404(client):
    for path in ["/api/words/9", "/api/sources/9", "/api/sources/9/delete-preview"]:
        assert client.get(path).status_code == 404
    assert client.patch("/api/encounters/9", json={"page": "1"}).status_code == 404
    assert client.delete("/api/encounters/9").status_code == 404
    assert client.delete("/api/senses/9").status_code == 404


# -- Story: edit or delete a word, an encounter or a book -------------------------------------------

def test_edit_encounter_sentence_page_book_and_meaning(client, book):
    other = client.post("/api/sources", json={"title": "Dune"}).json()
    body = save(client, book["id"], "obdurate", S1, sense={"definition": "stubborn"})
    eid = body["encounter"]["id"]
    r = client.patch(f"/api/encounters/{eid}", json={"sentence": "Fixed obdurate typo.", "page": 42, "source_id": other["id"]})
    assert r.status_code == 200
    e = r.json()
    assert (e["sentence"], e["page"], e["source_id"]) == ("Fixed obdurate typo.", "42", other["id"])
    assert client.patch(f"/api/encounters/{eid}", json={"clear_sense": True}).json()["sense_id"] is None
    assert client.patch(f"/api/encounters/{eid}", json={"sentence": "  "}).status_code == 422


def test_edit_word_and_rename_conflict_offers_merge(client, book):
    a = save(client, book["id"], "ameliorated", "Rest ameliorated him.")
    b = save(client, book["id"], "ameliorate", "To ameliorate it.", sense={"definition": "make better"})
    r = client.patch(f"/api/words/{a['word']['id']}", json={"headword": "Ameliorate"})
    assert r.status_code == 409 and r.json()["word_id"] == b["word"]["id"]
    merged = client.post(f"/api/words/{a['word']['id']}/merge", json={"into_word_id": b["word"]["id"]}).json()
    assert len(merged["encounters"]) == 2
    assert {e["surface_form"] for e in merged["encounters"]} == {"ameliorated", ""}
    assert client.get(f"/api/words/{a['word']['id']}").status_code == 404
    ok = client.patch(f"/api/words/{b['word']['id']}", json={"headword": "Ameliorate", "phonetic": "/x/"}).json()
    assert {e["surface_form"] for e in ok["encounters"]} == {"ameliorate", "ameliorated"}
    assert ok["headword"] == "Ameliorate" and ok["phonetic"] == "/x/"
    assert client.post(f"/api/words/{b['word']['id']}/merge", json={"into_word_id": b["word"]["id"]}).status_code == 422


def test_merge_deduplicates_identical_meanings(client, book):
    a = save(client, book["id"], "ameliorated", "Rest ameliorated him.", sense={"definition": "make better", "part_of_speech": "verb"})
    b = save(client, book["id"], "ameliorate", "To ameliorate it.", sense={"definition": "make better", "part_of_speech": "verb"})
    merged = client.post(f"/api/words/{a['word']['id']}/merge", json={"into_word_id": b["word"]["id"]}).json()
    assert len(merged["senses"]) == 1
    assert {e["sense_id"] for e in merged["encounters"]} == {merged["senses"][0]["id"]}


def test_edit_and_delete_meaning(client, book):
    body = save(client, book["id"], "obdurate", S1, sense={"definition": "stubborn"})
    sid = body["encounter"]["sense_id"]
    s = client.patch(f"/api/senses/{sid}", json={"definition": "very stubborn"}).json()
    assert s["definition"] == "very stubborn" and s["origin"] == "user"
    assert client.delete(f"/api/senses/{sid}").status_code == 204
    w = client.get(f"/api/words/{body['word']['id']}").json()
    assert w["senses"] == [] and w["encounters"][0]["sense_id"] is None


def test_delete_encounter_keeps_word_until_last_one(client, book):
    a = save(client, book["id"], "obdurate", S1)
    b = save(client, book["id"], "obdurate", "Again obdurate.")
    r = client.delete(f"/api/encounters/{a['encounter']['id']}").json()
    assert r["word_deleted"] is False
    r = client.delete(f"/api/encounters/{b['encounter']['id']}").json()
    assert r["word_deleted"] is True
    assert client.get("/api/words").json() == []
    assert client.get("/api/health").json()["words"] == 0


def test_delete_word_removes_its_encounters_and_meanings(client, book):
    body = save(client, book["id"], "obdurate", S1, sense={"definition": "stubborn"})
    assert client.delete(f"/api/words/{body['word']['id']}").json()["deleted_encounters"] == 1
    h = client.get("/api/health").json()
    assert h["words"] == 0 and h["encounters"] == 0 and h["sources"] == 1


def test_delete_book_that_has_words(client, book):
    other = client.post("/api/sources", json={"title": "Dune"}).json()
    save(client, book["id"], "obdurate", S1)
    save(client, book["id"], "laconic", "A laconic reply.")
    save(client, other["id"], "obdurate", "The obdurate desert.")
    preview = client.get(f"/api/sources/{book['id']}/delete-preview").json()
    assert preview == {"encounters": 2, "words_only_here": 1}
    assert client.delete(f"/api/sources/{book['id']}").json() == {"deleted_encounters": 2, "deleted_words": 1}
    [w] = client.get("/api/words").json()
    assert w["headword"] == "obdurate" and w["encounter_count"] == 1
    assert client.get("/api/current-source").json()["source"] is None  # it was the current book


def test_edit_book(client, book):
    r = client.patch(f"/api/sources/{book['id']}", json={"title": "Middlemarch (Penguin)", "author": ""}).json()
    assert r["title"] == "Middlemarch (Penguin)" and r["author"] == ""
    assert client.patch(f"/api/sources/{book['id']}", json={"title": ""}).status_code == 422


def test_unknown_source_kind_is_refused(client):
    assert client.post("/api/sources", json={"title": "Call", "kind": "meeting"}).status_code == 422


# -- the app shell --------------------------------------------------------------------------

def test_app_shell_and_install_files_are_served(client):
    assert "<main id=\"view\"" in client.get("/").text
    assert client.get("/sw.js").headers["content-type"].startswith("text/javascript")
    m = client.get("/manifest.webmanifest").json()
    assert m["display"] == "standalone" and {i["sizes"] for i in m["icons"]} >= {"192x192", "512x512"}
    for icon in ["icon-192.png", "icon-512.png", "icon-maskable-512.png", "apple-touch-icon.png", "icon.svg"]:
        assert client.get(f"/static/icons/{icon}").status_code == 200


# Bug (bug bash): "Ameliorated", capitalised only because it began the sentence, was
# stored with its capital for good. The lookup now suggests the dictionary's spelling.
def test_lookup_suggests_the_dictionary_spelling_for_a_new_word(client):
    assert client.get("/api/lookup", params={"word": "Obdurate"}).json()["headword"] == "obdurate"
    assert client.get("/api/lookup", params={"word": "Snollygoster"}).json()["headword"] == "Snollygoster"


# Bug (CI on Windows): two saves of the same new word arriving together could both
# try to create the word; one failed with "UNIQUE constraint failed: words.key".
def test_simultaneous_saves_of_the_same_new_word_both_succeed(store, book):
    app = create_app(store, "off")
    codes = []

    def post(i):
        with TestClient(app) as c:
            codes.append(c.post("/api/encounters", json={"word": "Laconic", "sentence": f"Laconic {i}.",
                                                         "source_id": book["id"], "client_id": f"tap-{i}"}).status_code)

    for _ in range(5):
        threads = [threading.Thread(target=post, args=(f"{_}-{i}",)) for i in range(8)]
        [t.start() for t in threads]
        [t.join() for t in threads]
    assert codes and all(c == 201 for c in codes), codes
    assert store.counts()["words"] == 1 and store.counts()["encounters"] == 40


# Bug (v0.1.6 review): the front end's copy of the version and its ?v= cache-busting
# strings were left at 0.1.3 for two releases, so phones could keep stale files.
def test_front_end_asset_versions_match_the_release():
    from lexicon_companion import __version__

    static = Path(__file__).resolve().parent.parent / "lexicon_companion" / "static"
    for name in ["index.html", "app.js", "sw.js", "manifest.webmanifest"]:
        text = (static / name).read_text(encoding="utf-8")
        found = set(re.findall(r"\?v=(\d+(?:\.\d+)+)", text))
        assert found == {__version__}, (name, found)
    assert f'"lexicon-shell-v{__version__}"' in (static / "sw.js").read_text(encoding="utf-8")
    # Bug (v0.1.6): browsers keep a favicon for its URL, so the new icon never showed
    # until the icon links carried the version too.
    index = (static / "index.html").read_text(encoding="utf-8")
    assert f"/static/icons/icon.svg?v={__version__}" in index
    assert f"/static/icons/apple-touch-icon.png?v={__version__}" in index

def test_rejects_empty_base_form_and_cross_language_links(client, book):
    english = save(client, book["id"], "bat", "A bat flew.")
    hindi = client.post("/api/sources", json={"title": "Hindi reader", "language": "hi"}).json()
    payload = {"source_id": hindi["id"], "word": "bat", "sentence": "bat"}
    for extra in ({"headword": "!!!"}, {"word_id": english["word"]["id"]}):
        assert client.post("/api/encounters", json={**payload, **extra}).status_code == 422
    other = save(client, hindi["id"], "bat", "bat")
    assert client.post(f"/api/words/{other['word']['id']}/merge",
                       json={"into_word_id": english["word"]["id"]}).status_code == 422
    assert len(client.get(f"/api/sources/{hindi['id']}").json()["encounters"]) == 1

def test_rename_book_rejects_duplicate_without_changing_either(client, book):
    other = client.post("/api/sources", json={"title": "Another book", "author": book["author"]}).json()
    path = f"/api/sources/{other['id']}"
    response = client.patch(path, json={"title": book["title"].upper()})
    assert response.status_code == 409 and response.json()["source_id"] == book["id"]
    assert client.get(path).json()["title"] == "Another book"


def test_lookup_sentence_in_body(client):
    result = client.post("/api/lookup", json={"word": "river", "sentence": "A river."})
    assert result.status_code == 200
    assert result.json()["contains_word"] is True


def test_browser_security_headers(client):
    headers = client.get("/").headers
    assert headers["x-content-type-options"] == "nosniff"
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert headers["referrer-policy"] == "no-referrer"
