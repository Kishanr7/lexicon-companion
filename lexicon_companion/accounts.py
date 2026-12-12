"""User accounts: invite-only sign-up, sign-in sessions, admin tools.

Each user's books and words live in their own SQLite file (data/users/<id>/), so the
word and book code needs no notion of users and one person's data can never leak into
another's. This module keeps only who the users are (accounts.sqlite).

- The first account is the admin. On a server others can reach, creating it needs the
  setup code (LEXICON_PASSWORD), so a stranger can't claim the server first.
- New users join only through an invite link the admin creates (single use, 7 days).
- A forgotten password is reset through a link the admin creates; no email service.
- Passwords are hashed with scrypt; sessions are random tokens stored as SHA-256
  hashes, so the database never holds anything that signs anyone in.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator

from .store import Conflict, Invalid, NotFound

COOKIE = "lexicon_session"
SESSION_DAYS = 365
SEEN_EVERY_MINUTES = 5  # how often a signed-in reader's last use is written
INVITE_DAYS = 7
MIN_PASSWORD = 10
USERNAME = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{1,29}$")
MAX_FAILURES, MAX_FAILURES_ALL, WINDOW = 5, 30, 15 * 60

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY,
    username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    is_admin      INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL,
    last_seen_at  TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash  TEXT PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at  TEXT NOT NULL,
    expires_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS invites (
    code_hash   TEXT PRIMARY KEY,
    kind        TEXT NOT NULL,             -- 'join' or 'reset'
    user_id     INTEGER REFERENCES users(id) ON DELETE CASCADE,  -- for 'reset'
    created_by  INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at  TEXT NOT NULL,
    expires_at  TEXT NOT NULL,
    used_at     TEXT
);
"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt$16384$8$1${salt.hex()}${key.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, key = stored.split("$")
        got = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(got.hex(), key)
    except (ValueError, TypeError):
        return False


class Accounts:
    def __init__(self, path: str | Path, setup_code: str | None = None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.setup_code = setup_code or None
        self.failures: dict[str, list[float]] = {}
        with self.connect() as db:
            db.executescript(SCHEMA)
            # Existing installations already have offline queues keyed by username.
            db.execute("BEGIN IMMEDIATE")
            if not any(row["name"] == "reader_key" for row in db.execute("PRAGMA table_info(users)")):
                db.execute("ALTER TABLE users ADD COLUMN reader_key TEXT")
                db.execute("UPDATE users SET reader_key=username")
                db.execute("CREATE UNIQUE INDEX users_reader_key ON users(reader_key)")

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def user_dir(self, user_id: int) -> Path:
        return self.path.parent / "users" / str(user_id)

    # -- rate limiting -------------------------------------------------------------------

    def _recent(self, key: str) -> int:
        now = time.monotonic()
        self.failures[key] = [t for t in self.failures.get(key, []) if now - t < WINDOW]
        return len(self.failures[key])

    def check_not_locked(self, ip: str) -> None:
        if self._recent(ip) >= MAX_FAILURES or self._recent("*") >= MAX_FAILURES_ALL:
            raise Conflict("Too many wrong attempts. Wait 15 minutes and try again.", locked=True)

    def _failed(self, ip: str) -> None:
        now = time.monotonic()
        self.failures.setdefault(ip, []).append(now)
        self.failures.setdefault("*", []).append(now)

    # -- users --------------------------------------------------------------------------------

    @staticmethod
    def _validate(username: str, password: str) -> str:
        username = (username or "").strip()
        if not USERNAME.match(username):
            raise Invalid("Usernames are 2-30 letters, numbers, dots, dashes or underscores.", "username")
        if len(password or "") < MIN_PASSWORD:
            raise Invalid(f"Use a password of at least {MIN_PASSWORD} characters.", "password")
        if len(password) > 200:
            raise Invalid("That password is too long.", "password")
        return username

    def count(self) -> int:
        with self.connect() as db:
            return db.execute("SELECT COUNT(*) FROM users").fetchone()[0]

    def _insert(self, db, username: str, password: str, is_admin: bool) -> dict:
        if db.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
            raise Conflict("That username is taken.", field="username")
        uid = db.execute("INSERT INTO users(username,password_hash,is_admin,created_at,reader_key) VALUES (?,?,?,?,?)",
                         (username, hash_password(password), int(is_admin), _iso(_now()), "r:" + secrets.token_hex(16))).lastrowid
        return self.get(uid, db)

    def get(self, user_id: int, db=None) -> dict:
        def q(d):
            row = d.execute("SELECT id, username, is_admin, created_at, last_seen_at, reader_key FROM users WHERE id=?",
                            (user_id,)).fetchone()
            if not row:
                raise NotFound("That account no longer exists.")
            return {**dict(row), "is_admin": bool(row["is_admin"])}
        if db is not None:
            return q(db)
        with self.connect() as d:
            return q(d)

    def setup(self, username: str, password: str, code: str | None, ip: str) -> dict:
        """Create the first account (the admin). Needs the setup code if one is set."""
        username = self._validate(username, password)
        if self.setup_code:
            self.check_not_locked(ip)
            if not hmac.compare_digest(_sha(code or ""), _sha(self.setup_code)):
                self._failed(ip)
                raise Invalid("That setup code isn't right. It's the LEXICON_PASSWORD set on the server.", "code")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
                raise Conflict("This server is already set up. Sign in instead.")
            return self._insert(db, username, password, True)

    def sign_in(self, username: str, password: str, ip: str) -> dict:
        self.check_not_locked(ip)
        with self.connect() as db:
            row = db.execute("SELECT * FROM users WHERE username=?", ((username or "").strip(),)).fetchone()
        # Always run scrypt, so a wrong username takes as long as a wrong password.
        ok = check_password(password or "", row["password_hash"] if row else hash_password("x" * 12))
        if not row or not ok:
            self._failed(ip)
            raise Invalid("That username or password isn't right.", "password")
        self.failures.pop(ip, None)
        return self.get(row["id"])

    def list(self) -> list[dict]:
        with self.connect() as db:
            rows = db.execute("SELECT id, username, is_admin, created_at, last_seen_at FROM users ORDER BY id").fetchall()
        return [{**dict(r), "is_admin": bool(r["is_admin"])} for r in rows]

    def delete(self, user_id: int) -> None:
        with self.connect() as db:
            if not db.execute("DELETE FROM users WHERE id=?", (user_id,)).rowcount:
                raise NotFound("That account no longer exists.")

    def change_password(self, user_id: int, current: str, new: str) -> None:
        with self.connect() as db:
            row = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
            if not row or not check_password(current or "", row["password_hash"]):
                raise Invalid("Your current password isn't right.", "current")
            self._validate(row["username"], new)
            db.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_password(new), user_id))
            db.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))  # sign out other devices

    # -- sessions --------------------------------------------------------------------------

    def new_session(self, user_id: int) -> str:
        token = secrets.token_urlsafe(32)
        with self.connect() as db:
            db.execute("INSERT INTO sessions VALUES (?,?,?,?)", (_sha(token), user_id, _iso(_now()),
                                                                  _iso(_now() + timedelta(days=SESSION_DAYS))))
            db.execute("UPDATE users SET last_seen_at=? WHERE id=?", (_iso(_now()), user_id))
        return token

    def user_for(self, token: str | None) -> dict | None:
        if not token or len(token) > 200:
            return None
        now = _now()
        with self.connect() as db:
            row = db.execute(
                "SELECT u.id, u.last_seen_at FROM sessions s JOIN users u ON u.id=s.user_id "
                "WHERE s.token_hash=? AND s.expires_at>?",
                (_sha(token), _iso(now))).fetchone()
            # Sign-ins last a year, so recording only new sign-ins left "last signed in"
            # stuck at the first one. Record use instead, at most every few minutes.
            if row and (row["last_seen_at"] or "") < _iso(now - timedelta(minutes=SEEN_EVERY_MINUTES)):
                db.execute("UPDATE users SET last_seen_at=? WHERE id=?", (_iso(now), row["id"]))
        return self.get(row["id"]) if row else None

    def end_session(self, token: str | None) -> None:
        if token:
            with self.connect() as db:
                db.execute("DELETE FROM sessions WHERE token_hash=?", (_sha(token),))

    # -- invites and reset links -------------------------------------------------------------

    def new_invite(self, created_by: int | None, kind: str = "join", user_id: int | None = None) -> str:
        if kind not in ("join", "reset") or (kind == "reset") != (user_id is not None):
            raise Invalid("Unknown kind of link.")
        if user_id is not None:
            self.get(user_id)
        code = secrets.token_urlsafe(18)
        with self.connect() as db:
            db.execute("INSERT INTO invites(code_hash,kind,user_id,created_by,created_at,expires_at) VALUES (?,?,?,?,?,?)",
                       (_sha(code), kind, user_id, created_by, _iso(_now()), _iso(_now() + timedelta(days=INVITE_DAYS))))
        return code

    def _invite(self, db, code: str, kind: str):
        row = db.execute("SELECT * FROM invites WHERE code_hash=? AND kind=?", (_sha(code or ""), kind)).fetchone()
        if not row or row["used_at"] or row["expires_at"] <= _iso(_now()):
            raise NotFound("This link has expired or was already used. Ask for a new one.")
        return row

    def check_invite(self, code: str, kind: str) -> dict:
        with self.connect() as db:
            row = self._invite(db, code, kind)
            out = {"kind": kind}
            if row["user_id"]:
                out["username"] = db.execute("SELECT username FROM users WHERE id=?", (row["user_id"],)).fetchone()[0]
            return out

    def join(self, code: str, username: str, password: str) -> dict:
        username = self._validate(username, password)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._invite(db, code, "join")
            user = self._insert(db, username, password, False)
            db.execute("UPDATE invites SET used_at=? WHERE code_hash=?", (_iso(_now()), row["code_hash"]))
            return user

    def reset(self, code: str, password: str) -> dict:
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._invite(db, code, "reset")
            username = db.execute("SELECT username FROM users WHERE id=?", (row["user_id"],)).fetchone()[0]
            self._validate(username, password)
            db.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_password(password), row["user_id"]))
            db.execute("DELETE FROM sessions WHERE user_id=?", (row["user_id"],))
            db.execute("UPDATE invites SET used_at=? WHERE code_hash=?", (_iso(_now()), row["code_hash"]))
            return self.get(row["user_id"], db)
