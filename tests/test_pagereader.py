"""The optional AI page reader: key handling, the request it sends, and every failure path."""

from types import SimpleNamespace

import anthropic
import httpx2
import pytest
from fastapi.testclient import TestClient

from lexicon_companion.api import create_app
from lexicon_companion.pagereader import DEFAULT_MODEL, PageReader, PageReaderError
from tests.conftest import FIXTURE_DICT

KEY = "sk-ant-test-0000000000"  # a made-up test value, never a real key
JPEG = b"\xff\xd8\xff" + b"0" * 100


class FakeClient:
    """Stands in for anthropic.Anthropic: records the request, returns or raises."""

    def __init__(self, reply="The page text.", stop="end_turn", error=None):
        self.calls, self.reply, self.stop, self.error = [], reply, stop, error
        self.messages = self

    def create(self, **kw):
        self.calls.append(kw)
        if self.error:
            raise self.error
        return SimpleNamespace(stop_reason=self.stop, content=[
            SimpleNamespace(type="text", text=self.reply)])


def make_reader(tmp_path, fake):
    reader = PageReader(tmp_path / "anthropic.key", client_factory=lambda key: fake)
    reader.save_key(KEY)
    return reader


def test_reader_is_off_until_a_key_is_saved(tmp_path, monkeypatch):
    monkeypatch.delenv("LEXICON_ANTHROPIC_KEY", raising=False)
    reader = PageReader(tmp_path / "anthropic.key")
    assert not reader.enabled
    with pytest.raises(PageReaderError, match="off"):
        reader.read(JPEG, "image/jpeg")
    reader.save_key(KEY)
    assert reader.enabled and (tmp_path / "anthropic.key").read_text() == KEY
    reader.save_key("")
    assert not reader.enabled


@pytest.mark.parametrize("bad", ["hello", "sk-ant-" + "x" * 400, "sk-ant-abc def", "AIzaSyGoogleKey"])
def test_reader_rejects_things_that_are_not_anthropic_keys(tmp_path, bad):
    with pytest.raises(ValueError, match="sk-ant-"):
        PageReader(tmp_path / "k").save_key(bad)


def test_reader_sends_the_photo_to_the_cheapest_model_without_thinking(tmp_path, monkeypatch):
    monkeypatch.delenv("LEXICON_PAGE_READER_MODEL", raising=False)
    fake = FakeClient(reply="  He was obdurate.\n\nShe was not.  ")
    reader = make_reader(tmp_path, fake)
    assert reader.read(JPEG, "image/jpeg") == "He was obdurate.\n\nShe was not."
    (call,) = fake.calls
    assert call["model"] == DEFAULT_MODEL == "claude-haiku-5-5"
    assert call["thinking"] == {"type": "disabled"} and call["output_config"] == {"effort": "low"}
    image, prompt = call["messages"][0]["content"]
    assert image["source"]["media_type"] == "image/jpeg" and image["source"]["data"]
    assert "Transcribe" in prompt["text"]


def test_reader_model_can_be_changed_by_the_server(tmp_path, monkeypatch):
    monkeypatch.setenv("LEXICON_PAGE_READER_MODEL", "claude-sonnet-5-5")
    assert PageReader(tmp_path / "k").model == "claude-sonnet-5-5"


@pytest.mark.parametrize("media, data, message", [
    ("image/jpeg", b"GIF89a" + b"0" * 100, "JPEG, PNG or WebP"),
    ("image/jpeg", b"not a picture", "JPEG, PNG or WebP"),
    ("image/jpeg", b"", "too large"),
    ("image/jpeg", b"0" * (5 * 1024 * 1024 + 1), "too large"),
])
def test_reader_checks_the_photo_before_sending(tmp_path, media, data, message):
    fake = FakeClient()
    with pytest.raises(PageReaderError, match=message):
        make_reader(tmp_path, fake).read(data, media)
    assert fake.calls == []


REQ = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


def status_error(cls, code):
    return cls("x", response=httpx2.Response(code, request=REQ), body=None)


@pytest.mark.parametrize("error, message", [
    (status_error(anthropic.AuthenticationError, 401), "key was refused"),
    (status_error(anthropic.PermissionDeniedError, 403), "isn't allowed"),
    (status_error(anthropic.RateLimitError, 429), "busy or out of credit"),
    (status_error(anthropic.InternalServerError, 500), "failed \\(500\\)"),
    (anthropic.APITimeoutError(request=REQ), "too long"),
    (anthropic.APIConnectionError(request=REQ), "Couldn't reach"),
])
def test_reader_turns_api_failures_into_plain_messages(tmp_path, error, message):
    with pytest.raises(PageReaderError, match=message):
        make_reader(tmp_path, FakeClient(error=error)).read(JPEG, "image/jpeg")


def test_reader_sends_the_type_the_bytes_really_are(tmp_path):
    # Regression: a phone sent a PNG labelled image/jpeg and Claude refused it with a 400.
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 100
    fake = FakeClient()
    make_reader(tmp_path, fake).read(png, "image/jpeg")
    assert fake.calls[0]["messages"][0]["content"][0]["source"]["media_type"] == "image/png"


def test_a_400_says_why(tmp_path):
    body = {"type": "error", "error": {"type": "invalid_request_error", "message": "Could not process image"}}
    error = anthropic.BadRequestError("x", response=httpx2.Response(400, request=REQ), body=body)
    with pytest.raises(PageReaderError, match=r"failed \(400\): Could not process image\."):
        make_reader(tmp_path, FakeClient(error=error)).read(JPEG, "image/jpeg")


@pytest.mark.parametrize("reply, text, page", [
    ("Page: 131\n\nShe was resplendent.", "She was resplendent.", "131"),
    ("Page: none\n\nShe was resplendent.", "She was resplendent.", None),
    ("page: - 7 -\nOne line.", "One line.", "7"),
    ("Page: none", "", None),
    ("No page line at all.", "No page line at all.", None),
])
def test_reader_finds_the_page_number(tmp_path, reply, text, page):
    reader = make_reader(tmp_path, FakeClient(reply=reply))
    assert reader.read_page(JPEG, "image/jpeg") == {"text": text, "page": page}


def test_reader_reports_a_refusal(tmp_path):
    with pytest.raises(PageReaderError, match="declined"):
        make_reader(tmp_path, FakeClient(stop="refusal")).read(JPEG, "image/jpeg")


# -- through the HTTP API -----------------------------------------------------------------

@pytest.fixture
def api(store, tmp_path):
    fake = FakeClient(reply="Nothing could ameliorate it.")
    reader = PageReader(tmp_path / "anthropic.key", client_factory=lambda key: fake)
    client = TestClient(create_app(store, f"fixture:{FIXTURE_DICT}", page_reader=reader))
    client.fake = fake
    return client


def test_read_page_says_off_without_a_key(api, monkeypatch):
    monkeypatch.delenv("LEXICON_ANTHROPIC_KEY", raising=False)
    assert api.get("/api/session").json()["page_reader"] is False
    r = api.post("/api/read-page", content=JPEG, headers={"content-type": "image/jpeg"})
    assert r.status_code == 409 and r.json()["reader"] == "off"


def test_admin_saves_key_then_a_photo_is_read(api):
    bad = api.put("/api/reader-settings", json={"anthropic_key": "not a key"})
    assert bad.status_code == 422 and bad.json()["field"] == "anthropic_key"
    r = api.put("/api/reader-settings", json={"anthropic_key": KEY})
    assert r.json() == {"anthropic_key_set": True, "model": "claude-haiku-5-5"}
    assert KEY not in r.text and KEY not in api.get("/api/reader-settings").text
    assert api.get("/api/session").json()["page_reader"] is True
    page = api.post("/api/read-page", content=JPEG, headers={"content-type": "image/jpeg"})
    assert page.status_code == 200 and page.json()["text"] == "Nothing could ameliorate it."
    assert page.json()["page"] is None
    api.fake.reply = "Page: 42\n\nNothing could ameliorate it."
    assert api.post("/api/read-page", content=JPEG, headers={"content-type": "image/jpeg"}).json()["page"] == "42"
    api.put("/api/reader-settings", json={"anthropic_key": ""})
    assert api.get("/api/session").json()["page_reader"] is False


def test_read_page_failure_is_reported_not_raised(api):
    api.put("/api/reader-settings", json={"anthropic_key": KEY})
    api.fake.error = status_error(anthropic.RateLimitError, 429)
    r = api.post("/api/read-page", content=JPEG, headers={"content-type": "image/jpeg"})
    assert r.status_code == 502 and "busy" in r.json()["error"]


def test_only_the_admin_sets_the_key_but_every_reader_can_scan(tmp_path, monkeypatch):
    monkeypatch.setenv("LEXICON_AI_DAILY_LIMIT", "1")
    from lexicon_companion.accounts import Accounts

    fake = FakeClient(reply="A page.")
    reader = PageReader(tmp_path / "anthropic.key", client_factory=lambda key: fake)
    app = create_app(None, "off", accounts=Accounts(tmp_path / "accounts.sqlite"), page_reader=reader)
    a, b = TestClient(app), TestClient(app)
    a.post("/api/setup", json={"username": "kish", "password": "a long enough password"})
    code = a.post("/api/invites", json={"kind": "join"}).json()["code"]
    b.post("/api/join", json={"code": code, "username": "friend", "password": "a long enough password"})
    assert b.put("/api/reader-settings", json={"anthropic_key": KEY}).status_code == 404
    assert b.get("/api/reader-settings").status_code == 404
    assert a.put("/api/reader-settings", json={"anthropic_key": KEY}).status_code == 200
    assert b.post("/api/read-page", content=JPEG, headers={"content-type": "image/jpeg"}).json()["text"] == "A page."
    assert b.post("/api/read-page", content=JPEG).status_code == 429
    assert a.post("/api/read-page", content=JPEG, headers={"content-type": "image/jpeg"}).status_code == 200
    assert TestClient(app).post("/api/read-page", content=JPEG, headers={"content-type": "image/jpeg"}).status_code == 401


def test_reading_a_page_does_not_block_the_server(tmp_path, monkeypatch):
    # Regression: the Claude call ran on the event loop, so every other request waited
    # for it (seconds per page, up to 90 s with a retry).
    import asyncio

    on_loop = []

    class Probe(FakeClient):
        def create(self, **kw):
            try:
                asyncio.get_running_loop()
                on_loop.append(True)
            except RuntimeError:
                on_loop.append(False)
            return super().create(**kw)

    from lexicon_companion.store import Store
    reader = make_reader(tmp_path, Probe())
    c = TestClient(create_app(Store(tmp_path / "s.sqlite"), f"fixture:{FIXTURE_DICT}", page_reader=reader))
    r = c.post("/api/read-page", content=JPEG, headers={"content-type": "image/jpeg"})
    assert r.status_code == 200 and on_loop == [False]


# -- reading a book cover (v0.1.10) ---------------------------------------------------------

@pytest.mark.parametrize("reply, found", [
    ("Title: The God of Small Things\nAuthor: Arundhati Roy", {"title": "The God of Small Things", "author": "Arundhati Roy"}),
    ("Title: गोदान\nAuthor: प्रेमचंद", {"title": "गोदान", "author": "प्रेमचंद"}),
    ("Title: **Middlemarch**\nAuthor: none", {"title": "Middlemarch", "author": ""}),
    ("Title: none", {"title": "", "author": ""}),
    ("I can't see a cover here.", {"title": "", "author": ""}),
])
def test_reader_reads_title_and_author_off_a_cover(tmp_path, reply, found):
    fake = FakeClient(reply=reply)
    assert make_reader(tmp_path, fake).read_cover(JPEG) == found
    (call,) = fake.calls
    assert call["max_tokens"] <= 200 and call["thinking"] == {"type": "disabled"}  # minimum cost
    assert "cover" in call["messages"][0]["content"][1]["text"]


def test_read_cover_endpoint(api, monkeypatch):
    monkeypatch.delenv("LEXICON_ANTHROPIC_KEY", raising=False)
    off = api.post("/api/read-cover", content=JPEG, headers={"content-type": "image/jpeg"})
    assert off.status_code == 409 and off.json()["reader"] == "off"
    api.put("/api/reader-settings", json={"anthropic_key": KEY})
    api.fake.reply = "Title: Middlemarch\nAuthor: George Eliot"
    r = api.post("/api/read-cover", content=JPEG, headers={"content-type": "image/jpeg"})
    assert r.json() == {"title": "Middlemarch", "author": "George Eliot"}
    assert api.get("/api/sources").json() == []  # nothing saved
    api.fake.error = anthropic.APIConnectionError(request=REQ)
    bad = api.post("/api/read-cover", content=JPEG, headers={"content-type": "image/jpeg"})
    assert bad.status_code == 502 and "Couldn't reach" in bad.json()["error"]
    blurry = api.post("/api/read-cover", content=b"not a picture", headers={"content-type": "image/jpeg"})
    assert blurry.status_code == 502 and "JPEG, PNG or WebP" in blurry.json()["error"]


def test_upload_and_daily_ai_limits(api, monkeypatch):
    monkeypatch.setenv("LEXICON_AI_DAILY_LIMIT", "1")
    api.put("/api/reader-settings", json={"anthropic_key": KEY})
    headers = {"content-type": "image/jpeg"}
    for path in ("/api/read-page", "/api/read-cover"):
        assert api.post(path, content=b"x" * (5 * 1024**2 + 1), headers=headers).status_code == 413
    assert api.post("/api/read-page", content=JPEG, headers=headers).status_code == 200
    assert api.post("/api/read-cover", content=JPEG, headers=headers).status_code == 429
    assert api.post("/api/ai-meaning", json={"word": "river", "sentence": "A river.", "language": "en"}).status_code == 429
