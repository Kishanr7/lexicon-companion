"""Book covers.

When a book is added, the server looks its cover up once on Open Library (the Internet
Archive's free catalogue: no key, no account) and stores the image next to the
database, so the phone never contacts a third party. Only the title and author are
sent. ``LEXICON_COVERS=off`` disables it; the app then draws a cover from the title.
The user can also upload a photo of their own copy's cover.
"""

from __future__ import annotations

import threading
import unicodedata
from pathlib import Path

import httpx

SEARCH = "https://openlibrary.org/search.json"
GOOGLE = "https://www.googleapis.com/books/v1/volumes"
# Largest first. Google lists only the sizes it has for each book.
GOOGLE_SIZES = ("extraLarge", "large", "medium", "small", "thumbnail", "smallThumbnail")
MIN_COVER_BYTES = 3000  # smaller "images" are Google's "no cover" placeholders
IMAGE = "https://covers.openlibrary.org/b/id/{id}-M.jpg"
MAX_BYTES = 5 * 1024 * 1024
TYPES = {b"\xff\xd8\xff": "jpg", b"\x89PNG": "png", b"RIFF": "webp"}


def _words(text: str) -> list[str]:
    """Lower-case words of letters or digits (any script), for comparing titles."""
    text = unicodedata.normalize("NFC", text or "").lower()
    # Letters, digits and combining marks (Devanagari vowel signs are marks, not letters).
    kept = "".join(c if unicodedata.category(c)[0] in "LMN" else " " for c in text)
    return [w for w in kept.split() if len(w) >= 2]


def cover_query(text: str, max_words: int = 12) -> str:
    """The words worth searching for in text read off a cover: OCR noise (single
    letters, symbols, repeated words) dropped, at most ``max_words`` kept."""
    seen, out = set(), []
    for w in _words(text):
        if w not in seen and not w.isdigit():
            seen.add(w)
            out.append(w)
    return " ".join(out[:max_words])


def title_match(title: str, text: str) -> float:
    """How much of a found title appears in the text read off the cover (0..1)."""
    tw, cw = _words(title), set(_words(text))
    return sum(w in cw for w in tw) / len(tw) if tw else 0.0


def sniff(data: bytes) -> str | None:
    """The image type from its first bytes (never trust a file name or header)."""
    for magic, ext in TYPES.items():
        if data.startswith(magic) and (ext != "webp" or data[8:12] == b"WEBP"):
            return ext
    return None


class Covers:
    def __init__(self, folder: Path, provider: str = "openlibrary", client: httpx.Client | None = None,
                 google_key=None):
        """``google_key`` is a function returning the admin's Google Books API key, or None."""
        self.folder = Path(folder)
        self.google_key = google_key or (lambda: None)
        self.provider = provider
        self.enabled = provider == "openlibrary"
        self.client = client or httpx.Client(timeout=httpx.Timeout(8.0, connect=4.0),
                                             headers={"User-Agent": "lexicon-companion (self-hosted)"},
                                             follow_redirects=True)

    def path(self, source_id: int) -> Path | None:
        for ext in ("jpg", "png", "webp"):
            p = self.folder / f"{source_id}.{ext}"
            if p.exists():
                return p
        return None

    def save(self, source_id: int, data: bytes) -> str:
        if len(data) > MAX_BYTES:
            raise ValueError("That picture is too large (at most 5 MB).")
        ext = sniff(data)
        if not ext:
            raise ValueError("That file isn't a JPEG, PNG or WebP picture.")
        self.remove(source_id)
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / f"{source_id}.{ext}").write_bytes(data)
        return ext

    def remove(self, source_id: int) -> None:
        for ext in ("jpg", "png", "webp"):
            (self.folder / f"{source_id}.{ext}").unlink(missing_ok=True)

    def find(self, title: str, author: str) -> bytes | None:
        """The best cover available: Google Books (largest size) if a key is set, then
        Open Library. Any failure just means 'no cover'."""
        if not self.enabled or not title:
            return None
        return self.find_google(title, author) or self.find_openlibrary(title, author)

    def _image(self, url: str) -> bytes | None:
        r = self.client.get(url)
        if r.status_code == 200 and sniff(r.content) and MIN_COVER_BYTES <= len(r.content) <= MAX_BYTES:
            return r.content
        return None

    def find_google(self, title: str, author: str) -> bytes | None:
        key = self.google_key()
        if not key:
            return None
        try:
            # With the author first; again without it, in case it's misspelt.
            queries = [f'intitle:"{title}" inauthor:"{author}"'] if author else []
            queries.append(f'intitle:"{title}"')
            for q in queries:
                items = self.client.get(GOOGLE, params={"q": q, "maxResults": 10, "key": key,
                                                        "fields": "items(id,volumeInfo/imageLinks)"}).json().get("items", [])
                for item in items:
                    if not item.get("volumeInfo", {}).get("imageLinks"):
                        continue
                    # The full record lists the larger sizes; search results only the small ones.
                    links = self.client.get(f"{GOOGLE}/{item['id']}", params={
                        "key": key, "fields": "volumeInfo/imageLinks"}).json().get("volumeInfo", {}).get("imageLinks", {})
                    links = links or item["volumeInfo"]["imageLinks"]
                    for size in GOOGLE_SIZES:
                        if links.get(size):
                            url = links[size].replace("http://", "https://").replace("&edge=curl", "")
                            data = self._image(url)
                            if data:
                                return data
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            return None
        return None

    def find_openlibrary(self, title: str, author: str) -> bytes | None:
        try:
            params = {"title": title, "limit": 5, "fields": "cover_i"}
            if author:
                params["author"] = author
            docs = self.client.get(SEARCH, params=params).json().get("docs", [])
            cover_id = next((d["cover_i"] for d in docs if d.get("cover_i")), None)
            if not cover_id:
                return None
            r = self.client.get(IMAGE.format(id=cover_id), params={"default": "false"})
            if r.status_code == 200 and sniff(r.content) and len(r.content) <= MAX_BYTES:
                return r.content
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return None
        return None

    def lookup(self, text: str, limit: int = 3) -> list[dict]:
        """Books matching the text read off a cover, best first: ``[{title, author}]``.

        Google Books when the admin saved a key, then Open Library. Only the cover's
        words are sent. A found title must share most of its words with the cover
        text, so OCR noise never fills the form with an unrelated book. Any failure
        (offline, slow, odd reply) just means no matches."""
        query = cover_query(text)
        if not self.enabled or len(query) < 3:
            return []
        found = self._lookup_google(query) or self._lookup_openlibrary(query)
        good, seen = [], set()
        for book in sorted(found, key=lambda b: -title_match(b["title"], text)):
            key = (book["title"].lower(), book["author"].lower())
            if title_match(book["title"], text) >= 0.5 and key not in seen:
                seen.add(key)
                good.append(book)
        return good[:limit]

    def _lookup_google(self, query: str) -> list[dict]:
        key = self.google_key()
        if not key:
            return []
        try:
            items = self.client.get(GOOGLE, params={
                "q": query, "maxResults": 10, "key": key,
                "fields": "items(volumeInfo(title,subtitle,authors))"}).json().get("items", [])
            return [{"title": str(i["volumeInfo"]["title"]).strip()[:300],
                     "author": ", ".join(i["volumeInfo"].get("authors", [])[:3])[:300]}
                    for i in items if i.get("volumeInfo", {}).get("title")]
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            return []

    def _lookup_openlibrary(self, query: str) -> list[dict]:
        try:
            docs = self.client.get(SEARCH, params={"q": query, "limit": 10,
                                                   "fields": "title,author_name"}).json().get("docs", [])
            return [{"title": str(d["title"]).strip()[:300],
                     "author": ", ".join(d.get("author_name", [])[:3])[:300]}
                    for d in docs if d.get("title")]
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            return []

    def fetch_later(self, source_id: int, title: str, author: str, on_done) -> None:
        """Find the cover in the background so adding a book stays instant."""
        if not self.enabled:
            return

        def run():
            data = self.find(title, author)
            if data and not self.path(source_id):
                self.save(source_id, data)
                on_done(source_id)

        threading.Thread(target=run, daemon=True).start()
