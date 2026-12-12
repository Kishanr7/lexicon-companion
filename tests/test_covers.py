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
    assert client.put(f"/api/sources/{book['id']}/cover", content=big).status_code == 413
    assert client.put("/api/sources/999/cover", content=JPEG).status_code == 404


def test_deleting_a_book_deletes_its_cover(client, book, store):
    client.put(f"/api/sources/{book['id']}/cover", content=JPEG)
    client.delete(f"/api/sources/{book['id']}")
    assert client.app.state.covers.path(book["id"]) is None


BIG = b"\xff\xd8\xff\xe0" + b"1" * 5000      # a real-sized cover
PLACEHOLDER = b"\x89PNG\r\n\x1a\n" + b"0" * 900  # Google's tiny "no cover" image


def fake_google(seen, links, items=True, ol_cover=None):
    def handler(request: httpx.Request):
        seen.append(str(request.url))
        path = request.url.path
        if path == "/books/v1/volumes":
            q = request.url.params["q"]
            has = items and ("inauthor" not in q or "Datta" in q)  # the misspelt author finds nothing
            return httpx.Response(200, json={"items": [{"id": "abc", "volumeInfo": {"imageLinks": {"thumbnail": "http://books.google/t&edge=curl"}}}]} if has else {})
        if path == "/books/v1/volumes/abc":
            return httpx.Response(200, json={"volumeInfo": {"imageLinks": links}})
        if path == "/search.json":
            return httpx.Response(200, json={"docs": [{"cover_i": 9}] if ol_cover else []})
        if "large" in str(request.url):
            return httpx.Response(200, content=BIG)
        if "small" in str(request.url) or "/t" in path:
            return httpx.Response(200, content=PLACEHOLDER)
        return httpx.Response(200, content=ol_cover or b"")
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_google_books_gives_the_largest_cover(tmp_path):
    seen = []
    client = fake_google(seen, {"small": "http://img/small", "large": "http://img/large&edge=curl"})
    covers = Covers(tmp_path, "openlibrary", client, google_key=lambda: "KEY123")
    assert covers.find("The Boy with a Broken Heart", "Durjoy Datta") == BIG
    assert any(u.startswith("https://img/large") and "edge=curl" not in u for u in seen)


def test_misspelt_author_still_finds_the_book(tmp_path):
    seen = []
    covers = Covers(tmp_path, "openlibrary", fake_google(seen, {"large": "http://img/large"}), google_key=lambda: "K")
    assert covers.find("The Boy with a Broken Heart", "Durjoy Dutta") == BIG
    assert sum("inauthor" in u for u in seen) == 1  # retried on title only


def test_google_placeholder_is_ignored_and_open_library_is_the_fallback(tmp_path):
    seen = []
    covers = Covers(tmp_path, "openlibrary", fake_google(seen, {"small": "http://img/small"}, ol_cover=BIG), google_key=lambda: "K")
    assert covers.find("Middlemarch", "") == BIG and any("/search.json" in u for u in seen)


def test_without_a_key_google_is_never_asked(tmp_path):
    seen = []
    Covers(tmp_path, "openlibrary", fake_google(seen, {"large": "http://img/large"})).find("Dune", "")
    assert not any("googleapis" in u for u in seen)


def test_find_cover_online_for_an_existing_book(store, tmp_path):
    seen = []
    covers = Covers(tmp_path / "c", "openlibrary", fake_google(seen, {"large": "http://img/large"}))
    c = TestClient(create_app(store, "off", covers=covers))
    b = c.post("/api/sources", json={"title": "The Boy with a Broken Heart", "author": "Durjoy Dutta"}).json()
    assert c.post(f"/api/sources/{b['id']}/cover/find").json()["found"] is False  # no key yet
    assert c.put("/api/cover-settings", json={"google_books_key": "<script>"}).status_code == 422
    r = c.put("/api/cover-settings", json={"google_books_key": "AIzaTestKey_123-abc"}).json()
    assert r == {"enabled": True, "google_books_key_set": True}
    assert "AIza" not in c.get("/api/cover-settings").text  # the key is never sent back
    found = c.post(f"/api/sources/{b['id']}/cover/find").json()
    assert found["found"] and found["source"]["cover"] == "online"
    assert c.get(f"/api/sources/{b['id']}/cover").content == BIG
    assert c.put("/api/cover-settings", json={"google_books_key": ""}).json()["google_books_key_set"] is False


def test_only_the_admin_sees_cover_settings(tmp_path):
    from lexicon_companion.accounts import Accounts
    accounts = Accounts(tmp_path / "accounts.sqlite")
    app = create_app(None, "off", accounts=accounts, covers=Covers(tmp_path / "c", "openlibrary"))
    a = TestClient(app)
    a.post("/api/setup", json={"username": "kishan", "password": "a long enough password"})
    code = a.post("/api/invites", json={"kind": "join"}).json()["code"]
    b = TestClient(app)
    b.post("/api/join", json={"code": code, "username": "friend", "password": "a long enough password"})
    assert a.get("/api/cover-settings").status_code == 200
    assert b.get("/api/cover-settings").status_code == 404
    assert b.put("/api/cover-settings", json={"google_books_key": "x"}).status_code == 404


# -- scanning a cover to add a book (v0.1.10) ----------------------------------------------

def fake_catalogue(google=None, openlibrary=None, fail=False):
    """Google Books and Open Library search replies; records every request."""
    seen = []

    def handler(request: httpx.Request):
        seen.append(request.url)
        if fail:
            raise httpx.ConnectError("offline")
        if "googleapis" in request.url.host:
            return httpx.Response(200, json={"items": [{"volumeInfo": b} for b in (google or [])]})
        return httpx.Response(200, json={"docs": openlibrary or []})

    return httpx.Client(transport=httpx.MockTransport(handler)), seen


def test_cover_query_drops_ocr_noise():
    from lexicon_companion.covers import cover_query
    assert cover_query("THE  GOD of | SMALL ~ things\n— a NOVEL 1997 —\nArundhati Roy  roy") == \
        "the god of small things novel arundhati roy"
    assert cover_query("~ | . ,") == ""
    assert cover_query("गोदान — प्रेमचंद") == "गोदान प्रेमचंद"  # vowel signs stay in the word


def test_cover_text_finds_the_real_title_and_author_on_open_library(tmp_path):
    client, seen = fake_catalogue(openlibrary=[
        {"title": "A Field Guide to Birds", "author_name": ["Someone Else"]},  # unrelated: dropped
        {"title": "The God of Small Things", "author_name": ["Arundhati Roy"]},
        {"title": "The God of Small Things", "author_name": ["Arundhati Roy"]},  # duplicate edition
    ])
    covers = Covers(tmp_path, "openlibrary", client)
    found = covers.lookup("THE GOD OF\nSMALL THINGS\n~ arundhati roy ~")
    assert found == [{"title": "The God of Small Things", "author": "Arundhati Roy"}]
    assert seen[0].params["q"] == "the god of small things arundhati roy"  # only the cover's words


def test_google_books_is_asked_first_when_the_admin_saved_a_key(tmp_path):
    client, seen = fake_catalogue(google=[{"title": "Middlemarch", "authors": ["George Eliot"]}],
                                  openlibrary=[{"title": "Middlemarch", "author_name": ["Wrong"]}])
    covers = Covers(tmp_path, "openlibrary", client, google_key=lambda: "K")
    assert covers.lookup("MIDDLEMARCH george eliot") == [{"title": "Middlemarch", "author": "George Eliot"}]
    assert len(seen) == 1 and "googleapis" in seen[0].host


def test_open_library_is_the_fallback_when_google_has_nothing(tmp_path):
    client, seen = fake_catalogue(google=[], openlibrary=[{"title": "Middlemarch", "author_name": ["George Eliot"]}])
    covers = Covers(tmp_path, "openlibrary", client, google_key=lambda: "K")
    assert covers.lookup("Middlemarch")[0]["author"] == "George Eliot"
    assert len(seen) == 2


def test_hindi_cover_finds_the_hindi_title(tmp_path):
    client, _ = fake_catalogue(openlibrary=[{"title": "गोदान", "author_name": ["प्रेमचंद"]}])
    assert Covers(tmp_path, "openlibrary", client).lookup("गोदान\nप्रेमचंद") == [{"title": "गोदान", "author": "प्रेमचंद"}]


def test_cover_lookup_failures_mean_no_matches(tmp_path):
    offline, _ = fake_catalogue(fail=True)
    assert Covers(tmp_path, "openlibrary", offline).lookup("Middlemarch") == []
    garbage = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"<html>")))
    assert Covers(tmp_path, "openlibrary", garbage).lookup("Middlemarch") == []
    nothing, seen = fake_catalogue()
    assert Covers(tmp_path, "openlibrary", nothing).lookup("~ | .") == [] and seen == []  # blurry photo: nothing asked
    assert Covers(tmp_path, "off", nothing).lookup("Middlemarch") == [] and seen == []


def test_book_lookup_endpoint_fills_nothing_in_by_itself(store, tmp_path):
    client, _ = fake_catalogue(openlibrary=[{"title": "Middlemarch", "author_name": ["George Eliot"]}])
    c = TestClient(create_app(store, "off", covers=Covers(tmp_path, "openlibrary", client)))
    r = c.post("/api/book-lookup", json={"text": "MIDDLEMARCH\nGeorge Eliot"}).json()
    assert r == {"enabled": True, "matches": [{"title": "Middlemarch", "author": "George Eliot"}]}
    assert c.get("/api/sources").json() == []  # never saved silently
    off = TestClient(create_app(store, "off", covers=Covers(tmp_path, "off", client)))
    assert off.post("/api/book-lookup", json={"text": "Middlemarch"}).json() == {"enabled": False, "matches": []}


def test_a_cover_photo_uploaded_while_the_search_runs_is_kept(tmp_path):
    import threading

    release = threading.Event()

    def slow(request):
        release.wait(3)
        if request.url.path == "/search.json":
            return httpx.Response(200, json={"docs": [{"cover_i": 1}]})
        return httpx.Response(200, content=JPEG)

    covers = Covers(tmp_path, "openlibrary", httpx.Client(transport=httpx.MockTransport(slow)))
    done = []
    covers.fetch_later(7, "Middlemarch", "", done.append)
    covers.save(7, PNG)  # the reader's own photo arrives first
    release.set()
    time.sleep(0.3)
    assert covers.path(7).read_bytes() == PNG and done == []
