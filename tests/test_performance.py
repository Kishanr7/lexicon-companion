"""Saving and opening pages must feel instant with about 1,000 saved words.

Budgets are generous so the test is stable on slow CI machines; locally every call
is well under them. The numbers are printed with ``pytest -s``.
"""

import random
import time

import pytest
from fastapi.testclient import TestClient

from lexicon_companion.api import create_app
from lexicon_companion.store import Store

BUDGET = 0.25  # seconds per request


@pytest.fixture(scope="module")
def big(tmp_path_factory):
    store = Store(tmp_path_factory.mktemp("perf") / "perf.sqlite")
    rng = random.Random(7)
    books = [store.create_source(f"Book {i}", f"Author {i}")["id"] for i in range(12)]
    letters = "abcdefghijklmnopqrstuvwxyz"
    words = set()
    while len(words) < 1000:
        words.add("".join(rng.choice(letters) for _ in range(rng.randint(5, 11))))
    for w in sorted(words):
        for _ in range(rng.choice([1, 1, 1, 2, 3])):
            store.save_encounter(word=w, source_id=rng.choice(books), page=str(rng.randint(1, 600)),
                                 sentence=f"A long sentence from a real-looking page where the word {w} appears once.",
                                 sense={"definition": f"Meaning of {w}", "part_of_speech": "noun"})
    store.set_current_source(books[0])
    return TestClient(create_app(store, "off")), books, sorted(words)


def timed(fn):
    t = time.perf_counter()
    r = fn()
    return time.perf_counter() - t, r


@pytest.mark.parametrize("path", [
    "/api/words", "/api/words?sort=alpha", "/api/words?q=ab", "/api/sources", "/api/current-source",
    "/api/recent?source_id=1", "/api/sources/1", "/api/words/500", "/api/health",
])
def test_pages_load_fast_with_1000_words(big, path):
    client, _, _ = big
    client.get(path)  # warm up
    elapsed, r = timed(lambda: client.get(path))
    assert r.status_code == 200
    print(f"{path}: {elapsed * 1000:.1f} ms")
    assert elapsed < BUDGET


def test_word_list_returns_all_1000(big):
    client, _, _ = big
    assert len(client.get("/api/words").json()) == 1000


def test_lookup_and_save_fast_with_1000_words(big):
    client, books, words = big
    elapsed, r = timed(lambda: client.get("/api/lookup", params={"word": words[400]}))
    assert r.json()["existing"] is not None and elapsed < BUDGET
    elapsed, r = timed(lambda: client.post("/api/encounters", json={
        "word": words[400], "sentence": "Met again here.", "source_id": books[1], "page": "9"}))
    assert r.status_code == 201
    print(f"lookup+save: {elapsed * 1000:.1f} ms")
    assert elapsed < BUDGET


def test_export_fast_with_1000_words(big):
    client, _, _ = big
    elapsed, r = timed(lambda: client.get("/api/export.csv"))
    assert r.status_code == 200 and elapsed < 2
