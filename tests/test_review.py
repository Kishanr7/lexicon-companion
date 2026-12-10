import csv
import io
import json
import sqlite3

from lexicon_companion.store import MIGRATIONS, Store
from tests.conftest import save


def submit_guess(client, card, client_id, mode="meaning", text="move through the air", **extra):
    return client.post(f"/api/review/{card['id']}/guesses", json={
        "client_id": client_id, "encounter_id": card["encounter_id"], "context": card["context"],
        "mode": mode, "guess": text, "revision": card["review_revision"], **extra,
    })


def test_review_schedule_and_idempotent_guess_grade(client, book):
    save(client, book["id"], "flew", "It flew away.", headword="fly", sense={"definition": "travel by air"})
    day = "2026-12-10"
    def due():
        return client.get("/api/review", params={"day": day}).json()

    card, = due()
    path = f"/api/review/{card['id']}"
    assert (card["surface_form"], card["definition"], card["title"]) == ("flew", "travel by air", book["title"])
    assert submit_guess(client, card, "first", text=" ").status_code == 422
    assert submit_guess(client, card, "first", text="x"*2001).status_code == 422
    guess = submit_guess(client, card, "first", text="", unknown=True)
    assert guess.status_code == 200
    assert submit_guess(client, card, "first", text="", unknown=True).json() == guess.json()
    grade = {"client_id": "first", "day": day, "revision": 0, "remembered": False}
    assert client.post(path, json=grade).json()["review_due"] == day
    assert client.post(path, json=grade).json()["review_revision"] == 1
    card, = due()
    assert submit_guess(client, card, "second", "cloze", "FLEW").json()["correct"]
    assert submit_guess(client, card, "elsewhere").status_code == 200
    grade.update(revision=1, client_id="second", remembered=True)
    assert client.post(path, json=grade).json()["review_due"] == "2026-12-11"
    assert client.post(path, json={**grade, "client_id": "elsewhere"}).status_code == 409
    assert due() == []
    day = "2026-12-11"
    card, = due()
    assert submit_guess(client, card, "third").status_code == 200
    grade.update(client_id="third", revision=2, day=day)
    assert client.post(path, json=grade).json()["review_due"] == "2026-12-14"
    data = client.get("/api/export.json").json()
    assert [g["self_grade"] for g in data["guesses"]] == [0, 1, None, 1]
    row, = csv.DictReader(io.StringIO(client.get("/api/export.csv").content.decode("utf-8-sig")))
    assert len(json.loads(row["guesses"])) == 4
    assert row["review_due"] == "2026-12-14"


def test_review_changed_or_deleted_word(client, book):
    save(client, book["id"], "word", "A word.")
    card, = client.get("/api/review?day=2026-12-10").json()
    assert card["definition"] is None
    assert submit_guess(client, card, "saved").status_code == 200
    client.patch(f"/api/encounters/{card['encounter_id']}", json={"sentence": "Changed word."}).raise_for_status()
    assert submit_guess(client, card, "stale").status_code == 409
    assert client.post(f"/api/review/{card['id']}", json={
        "client_id": "saved", "revision": 0, "day": "2026-12-10", "remembered": True,
    }).status_code == 409
    client.delete(f"/api/words/{card['id']}").raise_for_status()
    assert submit_guess(client, card, "deleted").status_code == 404


def test_v3_library_upgrades_in_place(tmp_path):
    path = tmp_path / "old.sqlite"
    with sqlite3.connect(path) as db:
        for i, migration in enumerate(MIGRATIONS[:3], 1):
            db.executescript(f"BEGIN; {migration} PRAGMA user_version={i}; COMMIT;")
        db.execute("INSERT INTO sources(id, title, created_at, updated_at) VALUES(1,'Book','a','b')")
        db.execute("INSERT INTO words(id,key,fold_key,headword,created_at,updated_at) VALUES(1,'old','old','old','a','b')")
        db.execute("INSERT INTO encounters(id,word_id,source_id,sentence,created_at,updated_at) VALUES(1,1,1,'An old book.','a','b')")
    store = Store(path)
    dump = store.export_all()
    assert dump["schema_version"] == 4 and dump["guesses"] == []
    assert dump["words"][0]["review_revision"] == 0
    assert dump["encounters"][0]["sentence"] == "An old book."


def test_batch_limit_and_schedule_intervals(client, book):
    for i in range(12):
        save(client, book["id"], f"term{i}", f"A sentence with term{i}.")
    day = "2026-12-10"
    cards = client.get("/api/review", params={"day": day}).json()
    assert len(cards) == len({card["id"] for card in cards}) == 10
    word_id = cards[0]["id"]
    for revision, due in enumerate(("2026-12-11", "2026-12-14", "2026-12-21", "2027-01-04", "2027-02-03")):
        card = client.get("/api/review", params={"day": day}).json()[0]
        assert card["id"] == word_id
        attempt = f"attempt-{revision}"
        assert submit_guess(client, card, attempt).status_code == 200
        response = client.post(f"/api/review/{word_id}", json={
            "client_id": attempt, "revision": revision, "day": day, "remembered": True,
        })
        assert response.json()["review_due"] == due
        day = due

def test_review_mode_saved_by_server(client):
    assert client.get("/api/review/preference").json() == {"mode": "meaning"}
    assert client.put("/api/review/preference", json={"mode": "cloze"}).status_code == 200
    assert client.put("/api/review/preference", json={"mode": "invalid"}).status_code == 422
    assert client.get("/api/review/preference").json() == {"mode": "cloze"}
