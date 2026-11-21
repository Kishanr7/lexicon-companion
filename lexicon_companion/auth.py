"""Optional password, for running the app on a server outside a trusted network.

With no password set (the default) nothing changes: the app is open to whoever can
reach it, which is right on a home network or Tailscale. With ``LEXICON_PASSWORD`` set,
every ``/api/`` call needs a session cookie that ``POST /api/login`` gives in exchange
for the password. The cookie lasts a year, so a phone signs in once.

The cookie holds an HMAC of the password made with a random secret kept in the data
folder: changing the password or deleting the secret signs every device out. Repeated
wrong passwords from one address are slowed down.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from pathlib import Path

COOKIE = "lexicon_session"
COOKIE_AGE = 365 * 24 * 3600
MAX_FAILURES = 5
MAX_FAILURES_ALL = 30  # across all addresses: forged addresses cannot dodge the limit
WINDOW = 15 * 60
OPEN_PATHS = {"/api/login", "/api/logout", "/api/session", "/api/ping"}


def load_secret(data_dir: str | Path) -> bytes:
    """A random secret stored next to the database, created on first use."""
    path = Path(data_dir) / "secret.key"
    if path.exists():
        return bytes.fromhex(path.read_text().strip())
    path.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_bytes(32)
    path.write_text(key.hex())
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return key


class Auth:
    def __init__(self, password: str | None, secret: bytes | None = None):
        self.password = password or None
        self.secret = secret or secrets.token_bytes(32)
        self.failures: dict[str, list[float]] = {}

    @property
    def required(self) -> bool:
        return self.password is not None

    def token(self) -> str:
        digest = hashlib.sha256((self.password or "").encode()).digest()
        return hmac.new(self.secret, b"session:v1:" + digest, hashlib.sha256).hexdigest()

    def valid(self, cookie: str | None) -> bool:
        if not self.required:
            return True
        # bytes: compare_digest rejects non-ASCII str, and a cookie can hold anything
        return bool(cookie) and hmac.compare_digest(cookie.encode(), self.token().encode())

    def check_password(self, attempt: str) -> bool:
        a = hashlib.sha256((attempt or "").encode()).digest()
        b = hashlib.sha256((self.password or "").encode()).digest()
        return hmac.compare_digest(a, b)

    def _recent(self, key: str) -> int:
        now = time.monotonic()
        self.failures[key] = [t for t in self.failures.get(key, []) if now - t < WINDOW]
        return len(self.failures[key])

    def locked(self, ip: str) -> bool:
        return self._recent(ip) >= MAX_FAILURES or self._recent("*") >= MAX_FAILURES_ALL

    def failed(self, ip: str) -> None:
        now = time.monotonic()
        self.failures.setdefault(ip, []).append(now)
        self.failures.setdefault("*", []).append(now)

    def succeeded(self, ip: str) -> None:
        self.failures.pop(ip, None)
