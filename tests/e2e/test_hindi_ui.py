"""Hindi books in the real UI, at every device size: a book's language, saving Devanagari
words, AI meanings, reading a Hindi page photo, and the bundled font."""

import base64
from pathlib import Path

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.conftest import capture, no_horizontal_scroll

pytestmark = pytest.mark.e2e

FONT = Path(__file__).parents[2] / "lexicon_companion" / "static" / "fonts" / "noto-sans-devanagari-devanagari-400-normal.woff2"
HINDI_PAGE = ["मेज़ पर तीन किताबें रखी थीं।", "लड़का चुपचाप बैठा रहा।"]


def add_hindi_book(page: Page, title="गोदान", author="प्रेमचंद"):
    expect(page.get_by_role("heading", name="What are you reading?")).to_be_visible()
    page.fill("#book-title", title)
    page.fill("#book-author", author)
    page.select_option("#book-language", "hi")
    page.get_by_role("button", name="Start reading").click()
    expect(page.locator("#current-book")).to_have_text(title)


def test_hindi_book_saves_words_and_matches_their_forms(ui: Page, server):
    add_hindi_book(ui)
    expect(ui.locator("#word")).to_have_attribute("lang", "hi")
    capture(ui, "किताबें।", "मेज़ पर तीन किताबें रखी थीं।", pick=0)  # Wiktionary: plural of किताब
    expect(ui.locator("#recent")).to_contain_text("किताब")
    word = server.store.find_word("किताब", "hi")
    assert word and word["encounters"][0]["surface_form"] == "किताबें"
    assert word["senses"][0]["definition"] == "book"
    assert server.store.find_word("किताब") is None  # not an English word

    ui.fill("#word", "किताब")
    ui.locator("#word").dispatch_event("change")
    expect(ui.locator("#met-before")).to_contain_text("You've met “किताब” before")
    no_horizontal_scroll(ui)

    ui.goto(f"{server.url}/#/words/{word['id']}")
    expect(ui.locator("mark").first).to_have_text("किताबें")  # vowel signs stay in the highlight
    no_horizontal_scroll(ui)
    assert ui.evaluate("document.fonts.load('16px \"Noto Sans Devanagari\"', 'क').then(f => f.length > 0)")


def test_hindi_dictionary_failure_still_saves_with_own_meaning(ui: Page, server):
    add_hindi_book(ui)
    capture(ui, "त्रुटि", "एक त्रुटि हुई।", own="mistake")
    expect(ui.locator("#recent")).to_contain_text("त्रुटि")
    assert server.store.find_word("त्रुटि", "hi")["senses"][0]["origin"] == "user"


def test_book_language_can_be_changed_later(ui: Page, server):
    b = server.store.create_source("कर्मभूमि", "प्रेमचंद")
    ui.goto(f"{server.url}/#/books/{b['id']}")
    ui.click("text=Manage this book")
    ui.click("#edit-book")
    expect(ui.locator("#book-language")).to_have_value("en")
    ui.select_option("#book-language", "hi")
    ui.get_by_role("button", name="Save book").click()
    expect(ui.locator("#book-stats")).to_contain_text("Hindi")
    assert server.store.get_source(b["id"])["language"] == "hi"


def test_hindi_page_text_functions(ui: Page):
    r = ui.evaluate("""async () => {
        const m = await import('/static/pagetext.js?v=0.1.10.1');
        return {
          split: m.splitSentences('राम घर गया। सीता आई॥ क्या तुम आओगे? हाँ। یہ کتاب ہے۔ کیا یہ؟ ہاں'),
          tokens: m.tokens('“किताबें।” लड़का').map(t => t.word),
          found: m.findSentences('राम आया। तीन किताबें थीं।', 'किताब'),
          pages: ['131\\nThe text goes on.', 'THE BOY WITH A BROKEN HEART  131\\nText', 'Text\\n- 42 -',
                  'Text\\nand more text', '1984 was the year it all began, and nobody\\nnoticed'].map(m.pageNumber),
        };
    }""")
    assert r["split"] == ["राम घर गया।", "सीता आई॥", "क्या तुम आओगे?", "हाँ।", "یہ کتاب ہے۔", "کیا یہ؟", "ہاں"]
    assert r["tokens"] == ["किताबें", None, "लड़का"]
    assert r["found"] == ["तीन किताबें थीं।"]
    assert r["pages"] == ["131", "131", "42", None, None]


def test_ai_meaning_for_a_hindi_word(ui: Page, server, tmp_path):
    from lexicon_companion.pagereader import PageReader
    from tests.test_pagereader import FakeClient

    fake = FakeClient(reply="adjective | stubborn, refusing to give way")
    reader = PageReader(tmp_path / "anthropic.key", client_factory=lambda key: fake)
    reader.save_key("sk-ant-test-0000000000")  # made-up test value
    server.app.state.page_reader = reader
    add_hindi_book(ui)
    ui.fill("#word", "ज़िद्दी")
    ui.fill("#sentence", "वह बहुत ज़िद्दी था।")
    ui.locator("#word").dispatch_event("change")
    ui.click("#ai-meaning")
    expect(ui.locator("#ai-senses")).to_contain_text("stubborn, refusing to give way")
    expect(ui.locator("#ai-senses .sense")).to_have_attribute("aria-pressed", "true")
    ui.click("#save")
    expect(ui.locator("#recent")).to_contain_text("ज़िद्दी")
    sense = server.store.find_word("ज़िद्दी", "hi")["senses"][0]
    assert (sense["origin"], sense["definition"]) == ("ai", "stubborn, refusing to give way")


@pytest.fixture(scope="module")
def hindi_photo(tmp_path_factory, browsers):
    """A PNG of a Hindi book page, drawn with the bundled font so it looks the same everywhere."""
    path = tmp_path_factory.mktemp("photo") / "hindi.png"
    font = base64.b64encode(FONT.read_bytes()).decode("ascii")
    ctx = browsers("chromium").new_context(viewport={"width": 1000, "height": 300})
    pg = ctx.new_page()
    pg.set_content(
        f"<style>@font-face{{font-family:D;src:url(data:font/woff2;base64,{font})}}</style>"
        "<body style='margin:0;background:#f3ecdc;padding:40px 50px;font:34px/1.7 D;color:#222'>"
        + "<br>".join(HINDI_PAGE) + "</body>")
    pg.evaluate("document.fonts.ready")
    pg.screenshot(path=str(path))
    ctx.close()
    return path


def test_hindi_photo_is_read_with_the_hindi_model(ui: Page, server, hindi_photo):
    add_hindi_book(ui)
    ui.set_input_files("#photo-input", str(hindi_photo))
    expect(ui.locator("#photo-status")).to_have_text("Tap the word you looked up:", timeout=90_000)
    ui.locator(".page-word", has_text="किताबें").first.click()
    expect(ui.locator("#word")).to_have_value("किताबें")
    expect(ui.locator("#sentence")).to_have_value(HINDI_PAGE[0])
