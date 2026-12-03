"""Scan a book's cover to add it (v0.1.10): the title and author are filled in for the
reader to check; nothing is saved until they tap the button."""

import httpx
import pytest
from playwright.sync_api import Page, expect

from lexicon_companion.covers import Covers

pytestmark = pytest.mark.e2e
OCR_TIMEOUT = 90_000  # first use loads the reader; slow CI machines need time


def picture(browsers, path, html, size=(600, 800)):
    ctx = browsers("chromium").new_context(viewport={"width": size[0], "height": size[1]})
    pg = ctx.new_page()
    pg.set_content(html)
    pg.screenshot(path=str(path))
    ctx.close()
    return path


@pytest.fixture(scope="module")
def cover_photo(tmp_path_factory, browsers):
    """A PNG that looks like a photographed book cover."""
    return picture(browsers, tmp_path_factory.mktemp("cover") / "cover.png",
                   "<body style='margin:0;background:#1d3557;color:#f1faee;font-family:Georgia,serif;"
                   "text-align:center;padding-top:160px'><div style='font-size:72px'>MIDDLEMARCH</div>"
                   "<div style='font-size:40px;margin-top:300px'>George Eliot</div></body>")


@pytest.fixture(scope="module")
def blank_photo(tmp_path_factory, browsers):
    """A photo with no readable text (blurry, or not a cover)."""
    return picture(browsers, tmp_path_factory.mktemp("blank") / "blank.png",
                   "<body style='margin:0;background:linear-gradient(#777,#999)'></body>")


def catalogue(server, tmp_path, docs=None, fail=False):
    """Open Library as the server sees it, without going online."""
    def handler(request: httpx.Request):
        if fail:
            raise httpx.ConnectError("offline")
        if request.url.path == "/search.json":
            return httpx.Response(200, json={"docs": docs or []})
        return httpx.Response(404)

    server.app.state.covers = Covers(tmp_path / "covers", "openlibrary", httpx.Client(transport=httpx.MockTransport(handler)))


def books(page: Page):
    return page.evaluate("fetch('/api/sources').then(r => r.json())")


def test_scanned_cover_fills_in_the_real_title_and_author(ui: Page, server, cover_photo, tmp_path):
    catalogue(server, tmp_path, [{"title": "Middlemarch", "author_name": ["George Eliot"]}])
    expect(ui.get_by_role("heading", name="What are you reading?")).to_be_visible()
    expect(ui.locator("#scan-cover")).to_be_visible()
    ui.set_input_files("#cover-input", str(cover_photo))
    expect(ui.locator("#cover-found")).to_be_visible(timeout=OCR_TIMEOUT)
    expect(ui.locator("#book-title")).to_have_value("Middlemarch")
    expect(ui.locator("#book-author")).to_have_value("George Eliot")
    expect(ui.locator("#cover-use-photo")).to_have_count(0)  # the cover comes from the search only
    assert books(ui) == []  # never saved silently
    ui.fill("#book-author", "George Eliot (Mary Ann Evans)")  # the reader can still correct it
    ui.get_by_role("button", name="Start reading").click()
    expect(ui.locator("#current-book")).to_have_text("Middlemarch")
    (book,) = books(ui)
    assert book["author"] == "George Eliot (Mary Ann Evans)" and book["cover"] != "upload"


def test_no_match_keeps_what_the_photo_shows_but_never_its_photo(ui: Page, server, cover_photo, tmp_path):
    # kish: a photo taken in dim light makes a poor cover, so the cover only ever comes
    # from the online search; the scan gives the title and author.
    catalogue(server, tmp_path, [{"title": "A Field Guide to Birds", "author_name": ["Someone"]}])
    ui.set_input_files("#cover-input", str(cover_photo))
    expect(ui.locator("#cover-no-match")).to_contain_text("No match found online", timeout=OCR_TIMEOUT)
    expect(ui.locator("#book-title")).to_have_value("MIDDLEMARCH")
    expect(ui.locator("#cover-use-photo")).to_have_count(0)
    ui.get_by_role("button", name="Start reading").click()
    expect(ui.locator("#current-book")).to_have_text("MIDDLEMARCH")
    (book,) = books(ui)
    assert book["cover"] != "upload"


def test_a_photo_with_no_text_says_so(ui: Page, server, blank_photo, tmp_path):
    catalogue(server, tmp_path)
    ui.set_input_files("#cover-input", str(blank_photo))
    expect(ui.locator("#cover-scan-error")).to_contain_text("No title found", timeout=OCR_TIMEOUT)
    expect(ui.locator("#book-title")).to_have_value("")
    assert books(ui) == []


def test_ai_reads_a_hindi_cover_when_the_catalogue_is_unreachable(ui: Page, server, cover_photo, tmp_path):
    from lexicon_companion.pagereader import PageReader
    from tests.test_pagereader import FakeClient

    fake = FakeClient(reply="Title: गोदान\nAuthor: प्रेमचंद")
    reader = PageReader(tmp_path / "anthropic.key", client_factory=lambda key: fake)
    reader.save_key("sk-ant-test-0000000000")  # made-up test value
    server.app.state.page_reader = reader
    catalogue(server, tmp_path, fail=True)
    ui.set_input_files("#cover-input", str(cover_photo))
    expect(ui.locator("#cover-no-match")).to_be_visible()
    expect(ui.locator("#book-title")).to_have_value("गोदान")
    expect(ui.locator("#book-author")).to_have_value("प्रेमचंद")
    expect(ui.locator("#book-language")).to_have_value("hi")
    assert len(fake.calls) == 1 and books(ui) == []


def test_adding_a_second_book_can_scan_its_cover_too(ui: Page, server, cover_photo, tmp_path):
    from tests.e2e.conftest import add_first_book

    catalogue(server, tmp_path, [{"title": "Middlemarch", "author_name": ["George Eliot"]}])
    add_first_book(ui, "Some Other Book", "")
    ui.goto(server.url + "#/books")
    ui.click("#new-book")
    ui.set_input_files("#cover-input", str(cover_photo))
    expect(ui.locator("#book-title")).to_have_value("Middlemarch", timeout=OCR_TIMEOUT)
