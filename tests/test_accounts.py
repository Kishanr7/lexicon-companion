"""Accounts: invite-only sign-up, each person's words kept apart, admin tools."""

import pytest
from fastapi.testclient import TestClient

from lexicon_companion.accounts import Accounts, check_password, hash_password
from lexicon_companion.api import create_app
from lexicon_companion.store import Store

PW = "a long enough password"


@pytest.fixture
def make(tmp_path):
    accounts = Accounts(tmp_path / "accounts.sqlite", setup_code="setup-code-123")
    app = create_app(None, "off", accounts=accounts)
    return lambda: ((lambda: TestClient(app)), accounts, tmp_path)


def setup_admin(c, username="kishan"):
    r = c.post("/api/setup", json={"username": username, "password": PW, "code": "setup-code-123"})
    assert r.status_code == 200, r.text
    return r.json()["user"]


def invite(c, **body):
    return c.post("/api/invites", json={"kind": "join", **body}).json()["code"]


def test_passwords_are_hashed_with_scrypt():
    h = hash_password(PW)
    assert h.startswith("scrypt$") and PW not in h
    assert check_password(PW, h) and not check_password("wrong password!", h) and not check_password(PW, "junk")


def test_first_account_needs_the_setup_code_and_becomes_admin(make):
    new, accounts, _ = make()
    c = new()
    assert c.get("/api/session").json()["setup_needed"] is True
    assert c.get("/api/words").status_code == 401
    r = c.post("/api/setup", json={"username": "kishan", "password": PW, "code": "wrong"})
    assert r.status_code == 422 and r.json()["field"] == "code"
    user = setup_admin(c)
    assert user["is_admin"] and c.get("/api/words").status_code == 200
    assert new().post("/api/setup", json={"username": "x2", "password": PW, "code": "setup-code-123"}).status_code == 409


@pytest.mark.parametrize("username,password,field", [
    ("a", PW, "username"), ("has space", PW, "username"), ("<script>", PW, "username"), ("ok_name", "short", "password"),
])
def test_bad_usernames_and_passwords_are_refused(make, username, password, field):
    new, _, _ = make()
    r = new().post("/api/setup", json={"username": username, "password": password, "code": "setup-code-123"})
    assert r.status_code == 422 and r.json()["field"] == field


def test_sign_in_out_and_session_cookie(make):
    new, _, _ = make()
    setup_admin(new())
    c = new()
    assert c.post("/api/login", json={"username": "kishan", "password": "nope nope nope"}).status_code == 422
    r = c.post("/api/login", json={"username": "KISHAN", "password": PW})  # usernames ignore case
    assert r.status_code == 200
    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Max-Age=31536000" in cookie
    assert c.get("/api/session").json()["user"]["username"] == "kishan"
    c.post("/api/logout")
    assert c.get("/api/words").status_code == 401


def test_each_persons_words_are_kept_apart(make):
    new, _, _ = make()
    a = new()
    setup_admin(a)
    code = invite(a)
    b = new()
    assert b.post("/api/join", json={"code": code, "username": "friend", "password": PW}).status_code == 200
    book = a.post("/api/sources", json={"title": "Middlemarch"}).json()
    a.post("/api/encounters", json={"word": "obdurate", "sentence": "He was obdurate.", "source_id": book["id"]})
    assert b.get("/api/words").json() == [] and b.get("/api/sources").json() == []
    assert b.get(f"/api/sources/{book['id']}").status_code == 404
    assert b.post("/api/encounters", json={"word": "x", "sentence": "x y", "source_id": book["id"]}).status_code == 404
    assert b.get("/api/export.csv").text.count("\n") == 1  # header only
    assert len(a.get("/api/words").json()) == 1


def test_invites_are_single_use_and_admin_only(make):
    new, _, _ = make()
    a = new()
    setup_admin(a)
    code = invite(a)
    assert new().get("/api/invite-check", params={"code": code}).json() == {"kind": "join"}
    b = new()
    b.post("/api/join", json={"code": code, "username": "friend", "password": PW})
    r = new().post("/api/join", json={"code": code, "username": "other", "password": PW})
    assert r.status_code == 404 and "expired or was already used" in r.json()["error"]
    assert b.post("/api/invites", json={"kind": "join"}).status_code == 404  # not the admin
    assert b.get("/api/users").status_code == 404
    assert new().post("/api/join", json={"code": "made-up", "username": "zed", "password": PW}).status_code == 404


def test_taken_username_is_refused(make):
    new, _, _ = make()
    a = new()
    setup_admin(a)
    r = new().post("/api/join", json={"code": invite(a), "username": "Kishan", "password": PW})
    assert r.status_code == 409


def test_admin_reset_link_sets_a_new_password_and_signs_out(make):
    new, _, _ = make()
    a = new()
    setup_admin(a)
    b = new()
    b.post("/api/join", json={"code": invite(a), "username": "friend", "password": PW})
    uid = [u for u in a.get("/api/users").json() if u["username"] == "friend"][0]["id"]
    code = a.post("/api/invites", json={"kind": "reset", "user_id": uid}).json()["code"]
    assert new().get("/api/invite-check", params={"code": code, "kind": "reset"}).json()["username"] == "friend"
    r = new().post("/api/reset", json={"code": code, "password": "a brand new password"})
    assert r.status_code == 200
    assert b.get("/api/words").status_code == 401  # old sessions end
    assert new().post("/api/login", json={"username": "friend", "password": "a brand new password"}).status_code == 200


def test_change_own_password_keeps_this_device_signed_in(make):
    new, _, _ = make()
    a = new()
    setup_admin(a)
    other = new()
    other.post("/api/login", json={"username": "kishan", "password": PW})
    assert a.post("/api/account/password", json={"current": "wrong one!!", "new": "x" * 12}).status_code == 422
    assert a.post("/api/account/password", json={"current": PW, "new": "another long password"}).status_code == 200
    assert a.get("/api/words").status_code == 200 and other.get("/api/words").status_code == 401


def test_admin_removes_a_user_and_their_data(make):
    new, accounts, _ = make()
    a = new()
    me = setup_admin(a)
    b = new()
    b.post("/api/join", json={"code": invite(a), "username": "friend", "password": PW})
    b.post("/api/sources", json={"title": "Dune"})
    uid = [u for u in a.get("/api/users").json() if u["username"] == "friend"][0]["id"]
    assert accounts.user_dir(uid).exists()
    assert a.delete(f"/api/users/{me['id']}").status_code == 422  # not yourself
    assert a.delete(f"/api/users/{uid}").json() == {"deleted": True}
    assert not accounts.user_dir(uid).exists() and b.get("/api/words").status_code == 401


def test_existing_single_user_data_moves_to_the_first_admin(tmp_path):
    old = Store(tmp_path / "lexicon.sqlite")
    src = old.create_source("Middlemarch")
    old.save_encounter(word="obdurate", source_id=src["id"], sentence="He was obdurate.")
    (tmp_path / "covers").mkdir()
    (tmp_path / "covers" / f"{src['id']}.jpg").write_bytes(b"\xff\xd8\xff" + b"0" * 10)
    accounts = Accounts(tmp_path / "accounts.sqlite")
    c = TestClient(create_app(None, "off", accounts=accounts))
    setup_admin(c)
    assert [w["headword"] for w in c.get("/api/words").json()] == ["obdurate"]
    assert c.get(f"/api/sources/{src['id']}/cover").status_code == 200
    assert not (tmp_path / "lexicon.sqlite").exists()


def test_repeated_wrong_passwords_are_locked_out(make):
    new, _, _ = make()
    setup_admin(new())
    c = new()
    for _ in range(5):
        c.post("/api/login", json={"username": "kishan", "password": "wrong wrong wrong"})
    r = c.post("/api/login", json={"username": "kishan", "password": PW})
    assert r.status_code == 409 and "15 minutes" in r.json()["error"]


def test_single_user_mode_needs_no_sign_in(client, monkeypatch):
    monkeypatch.delenv("LEXICON_ANTHROPIC_KEY", raising=False)
    assert client.get("/api/session").json() == {"accounts": False, "user": None, "setup_needed": False, "page_reader": False}
    assert client.get("/api/words").status_code == 200


def test_locked_out_admin_gets_a_reset_link_from_the_server(make, monkeypatch, capsys):
    new, accounts, tmp = make()
    setup_admin(new())
    monkeypatch.setenv("LEXICON_DATA_DIR", str(tmp))
    from lexicon_companion.cli import main
    main(["reset-link", "Kishan"])
    code = capsys.readouterr().out.split("/#/reset/")[1].split()[0]
    assert new().post("/api/reset", json={"code": code, "password": "recovered password"}).status_code == 200
    with pytest.raises(SystemExit):
        main(["reset-link", "nobody"])


# Bug (kish, 2026-12): "last sign in is not tracked correctly". Sign-ins last a year and
# last_seen_at was written only when signing in, so a reader who stays signed in and
# uses the app daily showed the date of their first sign-in for good.
def test_last_use_is_recorded_while_staying_signed_in(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone

    from lexicon_companion import accounts as acc

    start = datetime(2026, 11, 1, 9, 0, tzinfo=timezone.utc)
    clock = {"now": start}
    monkeypatch.setattr(acc, "_now", lambda: clock["now"])
    a = acc.Accounts(tmp_path / "accounts.sqlite")
    user = a.setup("kish", "a long enough password", None, "1.2.3.4")
    token = a.new_session(user["id"])
    assert a.list()[0]["last_seen_at"] == "2026-11-01T09:00:00Z"

    clock["now"] = start + timedelta(days=20)
    assert a.user_for(token)["id"] == user["id"]
    assert a.list()[0]["last_seen_at"] == "2026-11-21T09:00:00Z"

    # within a few minutes nothing is rewritten; after that it is
    clock["now"] = start + timedelta(days=20, minutes=2)
    a.user_for(token)
    assert a.list()[0]["last_seen_at"] == "2026-11-21T09:00:00Z"
    clock["now"] = start + timedelta(days=20, minutes=6)
    a.user_for(token)
    assert a.list()[0]["last_seen_at"] == "2026-11-21T09:06:00Z"

    # an expired or unknown token records nothing
    assert a.user_for("not-a-token") is None
    clock["now"] = start + timedelta(days=400)
    assert a.user_for(token) is None
    assert a.list()[0]["last_seen_at"] == "2026-11-21T09:06:00Z"



def test_recreated_reader_cannot_claim_previous_cache(make):
    new, accounts, _ = make()
    admin = new()
    setup_admin(admin)

    def join():
        client = new()
        user = client.post("/api/join", json={"code": invite(admin), "username": "friend", "password": PW}).json()["user"]
        return client, user

    _, old = join()
    assert admin.delete(f"/api/users/{old['id']}").status_code == 200
    client, replacement = join()
    assert replacement["reader_key"] != old["reader_key"]
    assert Accounts(accounts.path).get(replacement["id"])["reader_key"] == replacement["reader_key"]
    assert client.get("/api/sources", headers={"X-Lexicon-Reader": old["reader_key"]}).status_code == 401
