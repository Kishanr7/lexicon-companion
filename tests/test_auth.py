"""Optional password: off by default, and when on, nothing in /api/ is reachable without it."""

import pytest
from fastapi.testclient import TestClient

from lexicon_companion.api import create_app
from lexicon_companion.auth import Auth, load_secret

PW = "correct horse battery staple"


@pytest.fixture
def locked(store):
    return TestClient(create_app(store, "off", Auth(PW, b"k" * 32)))


def test_no_password_means_open_as_before(client):
    assert client.get("/api/session").json() == {"password_required": False, "signed_in": True}
    assert client.get("/api/words").status_code == 200
    assert client.post("/api/login", json={}).json() == {"signed_in": True}


def test_every_data_endpoint_needs_sign_in(locked):
    for method, path in [("GET", "/api/words"), ("GET", "/api/sources"), ("GET", "/api/health"), ("GET", "/api/export.csv"),
                         ("GET", "/api/export.json"), ("GET", "/api/lookup?word=x"), ("POST", "/api/encounters"),
                         ("DELETE", "/api/sources/1"), ("PUT", "/api/current-source")]:
        r = locked.request(method, path, json={})
        assert r.status_code == 401 and r.json()["sign_in"] is True, path
    assert locked.get("/api/ping").json() == {"ok": True}
    assert locked.get("/").status_code == 200  # the app shell holds no data
    assert locked.get("/api/session").json() == {"password_required": True, "signed_in": False}


def test_sign_in_sign_out(locked):
    assert locked.post("/api/login", json={"password": "wrong"}).status_code == 401
    r = locked.post("/api/login", json={"password": PW})
    assert r.status_code == 200
    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Max-Age=31536000" in cookie
    assert locked.get("/api/words").status_code == 200
    assert locked.get("/api/session").json()["signed_in"] is True
    locked.post("/api/logout")
    assert locked.get("/api/words").status_code == 401


def test_forged_or_odd_cookies_are_refused(locked):
    for value in ["", "abc", "0" * 64, "%C3%BC" * 20]:
        locked.cookies.set("lexicon_session", value)
        assert locked.get("/api/words").status_code == 401


def test_cookie_is_secure_over_https(store):
    c = TestClient(create_app(store, "off", Auth(PW)), base_url="https://words.example")
    assert "Secure" in c.post("/api/login", json={"password": PW}).headers["set-cookie"]


def test_changing_the_password_signs_everyone_out(store):
    secret = b"s" * 32
    a = TestClient(create_app(store, "off", Auth(PW, secret)))
    a.post("/api/login", json={"password": PW})
    b = TestClient(create_app(store, "off", Auth("new password", secret)))
    b.cookies = a.cookies
    assert b.get("/api/words").status_code == 401


def test_repeated_wrong_passwords_are_locked_out(locked):
    for _ in range(5):
        assert locked.post("/api/login", json={"password": "nope"}).status_code == 401
    r = locked.post("/api/login", json={"password": PW})
    assert r.status_code == 429 and "15 minutes" in r.json()["error"]


def test_forged_addresses_hit_the_overall_limit():
    auth = Auth(PW)
    for i in range(30):
        auth.failed(f"10.0.0.{i}")
    assert auth.locked("10.9.9.9")


def test_secret_is_created_once_and_kept(tmp_path):
    first = load_secret(tmp_path)
    assert len(first) == 32 and load_secret(tmp_path) == first
