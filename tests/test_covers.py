"""Book covers: found once on Open Library by the server, or uploaded by the user."""

import time

import httpx
from fastapi.testclient import TestClient

from lexicon_companion.api import create_app
from lexicon_companion.covers import Covers, sniff

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 100
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 100


def fake_library(cover_id=123, image=JPEG, fail=False):
    seen = []

    def handler(request: httpx.Request):
        seen.append(str(request.url))
        if fail:
            raise httpx.ConnectError("down")
        if request.url.path == "/search.json":
            return httpx.Response(200, json={"docs": [{"cover_i": cover_id}] if cover_id else []})
        return httpx.Response(200, content=image)

    return httpx.Client(transport=httpx.MockTransport(handler)), seen


def wait_for(fn, timeout=3):
    end = time.time() + timeout
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.05)
    return False


def test_sniff_trusts_bytes_not_names():
    assert sniff(JPEG) == "jpg" and sniff(PNG) == "png"
    assert sniff(b"RIFF1234WEBPxxxx") == "webp"
    assert sniff(b"<svg onload=alert(1)>") is None and sniff(b"RIFF1234WAVE") is None


def test_cover_is_found_in_the_background_and_served(store, tmp_path):
    client, seen = fake_library()
    covers = Covers(tmp_path / "covers", "openlibrary", client)
    c = TestClient(create_app(store, "off", covers=covers))
    b = c.post("/api/sources", json={"title": "Middlemarch", "author": "George Eliot"}).json()
    assert wait_for(lambda: c.get(f"/api/sources/{b['id']}").json()["cover"] == "openlibrary")
    r = c.get(f"/api/sources/{b['id']}/cover")
    assert r.status_code == 200 and r.content == JPEG
    assert "title=Middlemarch" in seen[0] and "author=George+Eliot" in seen[0]  # only title and author are sent


def test_no_cover_or_library_down_means_no_cover(store, tmp_path):
    for client, _ in [fake_library(cover_id=None), fake_library(fail=True), fake_library(image=b"<html>")]:
        covers = Covers(tmp_path / "c", "openlibrary", client)
        assert covers.find("Unknown Book", "") is None


def test_covers_off_sends_nothing(store, tmp_path):
    client, seen = fake_library()
    c = TestClient(create_app(store, "off", covers=Covers(tmp_path / "c", "off", client)))
    b = c.post("/api/sources", json={"title": "Dune"}).json()
    time.sleep(0.2)
    assert seen == [] and c.get(f"/api/sources/{b['id']}/cover").status_code == 404


def test_upload_replace_and_remove_own_cover(client, book):
    r = client.put(f"/api/sources/{book['id']}/cover", content=PNG, headers={"Content-Type": "image/png"})
    assert r.status_code == 200 and r.json()["cover"] == "upload"
    assert client.get(f"/api/sources/{book['id']}/cover").content == PNG
    client.put(f"/api/sources/{book['id']}/cover", content=JPEG)
    assert client.get(f"/api/sources/{book['id']}/cover").content == JPEG
    assert client.delete(f"/api/sources/{book['id']}/cover").json()["cover"] == ""
    assert client.get(f"/api/sources/{book['id']}/cover").status_code == 404


def test_upload_refuses_non_images_and_huge_files(client, book):
    assert client.put(f"/api/sources/{book['id']}/cover", content=b"<svg/>").status_code == 422
    big = JPEG + b"0" * (5 * 1024 * 1024)
    assert client.put(f"/api/sources/{book['id']}/cover", content=big).status_code == 422
    assert client.put("/api/sources/999/cover", content=JPEG).status_code == 404


def test_deleting_a_book_deletes_its_cover(client, book, store):
    client.put(f"/api/sources/{book['id']}/cover", content=JPEG)
    client.delete(f"/api/sources/{book['id']}")
    assert client.app.state.covers.path(book["id"]) is None
