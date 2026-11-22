"""Shelves: every book is on 'want to read', 'reading' or 'finished'."""

import sqlite3

from lexicon_companion.store import MIGRATIONS, Store
from tests.conftest import save


def test_new_book_goes_on_the_chosen_shelf(client):
    a = client.post("/api/sources", json={"title": "Dune"}).json()
    b = client.post("/api/sources", json={"title": "Emma", "shelf": "want"}).json()
    c = client.post("/api/sources", json={"title": "Ulysses", "shelf": "finished"}).json()
    assert (a["shelf"], b["shelf"], c["shelf"]) == ("reading", "want", "finished")
    assert a["started_at"] and b["started_at"] is None and c["finished_at"]
    assert [s["title"] for s in client.get("/api/sources", params={"shelf": "want"}).json()] == ["Emma"]
    assert len(client.get("/api/sources").json()) == 3


def test_moving_between_shelves_sets_dates(client):
    b = client.post("/api/sources", json={"title": "Emma", "shelf": "want"}).json()
    r = client.patch(f"/api/sources/{b['id']}", json={"shelf": "reading"}).json()
    assert r["shelf"] == "reading" and r["started_at"] and r["finished_at"] is None
    r = client.patch(f"/api/sources/{b['id']}", json={"shelf": "finished"}).json()
    assert r["finished_at"] and r["started_at"]
    r = client.patch(f"/api/sources/{b['id']}", json={"shelf": "reading"}).json()
    assert r["finished_at"] is None  # reading it again
    r = client.patch(f"/api/sources/{b['id']}", json={"title": "Emma (Penguin)"}).json()
    assert r["shelf"] == "reading" and r["title"] == "Emma (Penguin)"


def test_unknown_shelf_is_refused(client, book):
    assert client.post("/api/sources", json={"title": "X", "shelf": "read"}).status_code == 422
    assert client.patch(f"/api/sources/{book['id']}", json={"shelf": ""}).status_code == 422
    assert client.get("/api/sources", params={"shelf": "nope"}).status_code == 422


def test_words_stay_with_their_book_on_every_shelf(client, book):
    save(client, book["id"], "obdurate", "He remained obdurate.")
    client.patch(f"/api/sources/{book['id']}", json={"shelf": "finished"})
    b = client.get(f"/api/sources/{book['id']}").json()
    assert b["shelf"] == "finished" and b["encounters"][0]["headword"] == "obdurate"


def test_existing_database_upgrades_with_books_on_reading(tmp_path):
    path = tmp_path / "old.sqlite"
    db = sqlite3.connect(path)
    db.executescript(f"BEGIN; {MIGRATIONS[0]} PRAGMA user_version=1; COMMIT;")
    db.execute("INSERT INTO sources(kind,title,author,created_at,updated_at) "
               "VALUES ('book','Old','','2026-01-01T00:00:00.000000Z','2026-01-01T00:00:00.000000Z')")
    db.commit()
    db.close()
    [s] = Store(path).list_sources()
    assert s["shelf"] == "reading" and s["started_at"] == "2026-01-01T00:00:00.000000Z"
