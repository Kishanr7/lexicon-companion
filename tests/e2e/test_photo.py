"""Photo of the page: text recognition runs in the browser on a real image."""

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.conftest import add_first_book

pytestmark = pytest.mark.e2e

PAGE_TEXT = [
    "Dorothea had long been obdurate about the matter, and her",
    "uncle knew it. Nothing he said ameliorated the gloom of that",
    "house. His reply, when it came, was laconic, almost rude.",
]
OCR_TIMEOUT = 90_000  # first use loads the 7 MB reader; slow CI machines need time


@pytest.fixture(scope="module")
def page_photo(tmp_path_factory, browsers):
    """A PNG that looks like a photographed book page."""
    path = tmp_path_factory.mktemp("photo") / "page.png"
    ctx = browsers("chromium").new_context(viewport={"width": 1000, "height": 420})
    pg = ctx.new_page()
    pg.set_content(
        "<body style='margin:0;background:#f3ecdc;padding:40px 50px;font:30px/1.6 Georgia,serif;color:#222'>"
        + "<br>".join(PAGE_TEXT) + "</body>")
    pg.screenshot(path=str(path))
    ctx.close()
    return path


def test_page_text_functions(ui: Page):
    r = ui.evaluate("""async () => {
        const m = await import('/static/pagetext.js?v=0.1.1');
        return {
          clean: m.cleanOcr('It was amelio-\\nrated by\\nrest.\\n\\nNew para.'),
          split: m.splitSentences('He said “No.” Then he left! Was it 3 p.m.? Yes… “Fine,” she said.'),
          found: m.findSentences('It was obdurate. Rest ameliorated it. Nothing else.', 'ameliorate'),
          phrase: m.containsWord('Her raison d’être was gossip.', "raison d'être"),
          short: m.containsWord('A cat sat.', 'at'),
          tokens: m.tokens('“Obdurate,” he said.').map(t => t.word),
        };
    }""")
    assert r["clean"] == "It was ameliorated by rest.\nNew para."
    assert r["split"][0] == "He said “No.”" and r["split"][1] == "Then he left!"
    assert r["found"] == ["Rest ameliorated it."]
    assert r["phrase"] is True and r["short"] is False
    assert r["tokens"] == ["Obdurate", None, "he", None, "said"]


def test_photo_then_tap_the_word_fills_the_sentence(ui: Page, server, page_photo):
    add_first_book(ui)
    ui.set_input_files("#photo-input", str(page_photo))
    expect(ui.locator("#photo-status")).to_have_text("Tap the word you looked up:", timeout=OCR_TIMEOUT)
    ui.locator(".page-word", has_text="laconic").first.click()
    expect(ui.locator("#word")).to_have_value("laconic")
    expect(ui.locator("#sentence")).to_have_value("His reply, when it came, was laconic, almost rude.")
    ui.locator("#dict-senses .sense").first.click()
    ui.click("#save")
    expect(ui.locator("#recent")).to_contain_text("laconic")
    w = server.store.find_word("laconic")
    assert w["encounters"][0]["sentence"] == "His reply, when it came, was laconic, almost rude."
    # the photo text stays for the next word from the same page
    expect(ui.locator("#photo-status")).to_have_text("Tap the word you looked up:")


def test_typed_word_is_found_in_the_photo(ui: Page, server, page_photo):
    add_first_book(ui)
    ui.fill("#word", "ameliorate")
    ui.locator("#word").dispatch_event("change")
    ui.set_input_files("#photo-input", str(page_photo))
    expect(ui.locator("#photo-status")).to_contain_text("Found “ameliorate” in the photo", timeout=OCR_TIMEOUT)
    expect(ui.locator("#sentence")).to_have_value("Nothing he said ameliorated the gloom of that house.")


def test_a_file_that_is_not_a_picture_shows_an_error(ui: Page, server, tmp_path):
    add_first_book(ui)
    bad = tmp_path / "notes.png"
    bad.write_text("not really an image")
    ui.set_input_files("#photo-input", str(bad))
    expect(ui.locator("#photo-error")).to_be_visible(timeout=OCR_TIMEOUT)
    expect(ui.locator("#word")).to_be_editable()  # saving still works


# Bug (bug bash): after a photo the photo box filled much of a phone screen and pushed
# the meanings out of view, the same problem users hit with the Save button.
def test_photo_box_stays_small_once_the_sentence_is_found(ui: Page, server, page_photo):
    add_first_book(ui)
    ui.fill("#word", "laconic")
    ui.locator("#word").dispatch_event("change")
    ui.set_input_files("#photo-input", str(page_photo))
    expect(ui.locator("#photo-status")).to_contain_text("Found", timeout=OCR_TIMEOUT)
    box = ui.locator("#photo-panel").bounding_box()
    viewport = ui.viewport_size
    assert box["height"] < 0.22 * max(viewport["height"], 700), box


# The optional AI page reader (v0.1.8): Tesseract garbled real phone photos of books.
def ai_reader(server, tmp_path, fake):
    from lexicon_companion.pagereader import PageReader

    reader = PageReader(tmp_path / "anthropic.key", client_factory=lambda key: fake)
    reader.save_key("sk-ant-test-0000000000")  # made-up test value
    server.app.state.page_reader = reader


def test_ai_reader_reads_the_photo_when_the_admin_added_a_key(ui: Page, server, page_photo, tmp_path):
    from tests.test_pagereader import FakeClient

    fake = FakeClient(reply="Page: 131\n\nHe stood there, obdurate, while the rain came down.")
    ai_reader(server, tmp_path, fake)
    add_first_book(ui)
    ui.fill("#word", "obdurate")
    ui.set_input_files("#photo-input", str(page_photo))
    expect(ui.locator("#sentence")).to_have_value("He stood there, obdurate, while the rain came down.")
    expect(ui.locator("#page")).to_have_value("131")  # read from the photo, not typed
    (call,) = fake.calls
    assert call["messages"][0]["content"][0]["source"]["media_type"] == "image/jpeg"


def test_ai_reader_failure_falls_back_to_reading_on_the_device(ui: Page, server, page_photo, tmp_path):
    import anthropic
    from tests.test_pagereader import REQ, FakeClient

    ai_reader(server, tmp_path, FakeClient(error=anthropic.APIConnectionError(request=REQ)))
    add_first_book(ui)
    ui.set_input_files("#photo-input", str(page_photo))
    expect(ui.locator("#ai-fallback")).to_contain_text("Reading it on this device instead")
    expect(ui.locator("#photo-panel")).to_contain_text(PAGE_TEXT[0].split()[0], timeout=60000)

