"""Shelves home, book pages with covers, and reading appearance, in the real UI."""

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.conftest import add_first_book, capture

pytestmark = pytest.mark.e2e


def test_shelves_home_with_continue_reading(ui: Page, server):
    add_first_book(ui)
    capture(ui, "laconic", "A laconic reply.", pick=0)
    expect(ui.locator("#recent")).to_contain_text("laconic")
    ui.click("a[data-tab=books]")
    expect(ui.get_by_role("heading", name="Your shelves")).to_be_visible()
    expect(ui.locator("#continue")).to_contain_text("Middlemarch")
    expect(ui.locator("[data-shelf=reading] .book")).to_have_count(1)
    expect(ui.locator("[data-shelf=reading] .book")).to_contain_text("1 word")
    ui.click("#hero-save")  # one tap from home to saving a word
    expect(ui.locator("#current-book")).to_have_text("Middlemarch")


def test_add_books_to_each_shelf_and_move_them(ui: Page, server):
    add_first_book(ui)
    ui.click("a[data-tab=books]")
    ui.click("[data-shelf=want] .shelf-add")
    ui.fill("#book-title", "Piranesi")
    ui.get_by_role("button", name="Add to Want to read").click()
    expect(ui.locator("[data-shelf=want] .book")).to_contain_text("Piranesi")
    ui.click("#new-book")
    ui.locator("#add-book [data-shelf=finished]").click()
    ui.fill("#book-title", "Beloved")
    ui.get_by_role("button", name="Add to Finished").click()
    expect(ui.locator("[data-shelf=finished] .book")).to_contain_text("Beloved")
    ui.locator(".book", has_text="Piranesi").click()
    ui.locator(".book-head [data-shelf=reading]").click()
    expect(ui.locator("#toast")).to_contain_text("Moved to Reading now")
    ui.click("a[data-tab=books]")
    expect(ui.locator("[data-shelf=reading] .book")).to_have_count(2)
    shelves = {s["title"]: s["shelf"] for s in server.store.list_sources()}
    assert shelves == {"Middlemarch": "reading", "Piranesi": "reading", "Beloved": "finished"}


def test_book_page_shows_its_words_with_sentences(ui: Page, server):
    add_first_book(ui)
    capture(ui, "obdurate", "He remained obdurate.", pick=0)
    expect(ui.locator("#recent")).to_contain_text("obdurate")
    ui.click("a[data-tab=books]")
    ui.locator("#book-list a.book").first.click()
    expect(ui.locator("#book-words")).to_contain_text("He remained obdurate.")
    expect(ui.locator("#book-words mark")).to_have_text("obdurate")
    ui.click("#save-from-book")
    expect(ui.locator("#current-book")).to_have_text("Middlemarch")


def test_every_book_has_a_cover(ui: Page, server):
    add_first_book(ui, title="Middlemarch", author="George Eliot")
    ui.click("a[data-tab=books]")
    expect(ui.locator(".book .cover .drawn-title")).to_have_text("Middlemarch")
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 64  # a stored cover replaces the drawn one
    book_id = server.store.list_sources()[0]["id"]
    server.store.set_cover(book_id, "upload")
    (__import__("pathlib").Path(server.store.path).parent / "covers").mkdir(exist_ok=True)
    (__import__("pathlib").Path(server.store.path).parent / "covers" / f"{book_id}.png").write_bytes(png)
    ui.reload()
    # the bytes aren't a real picture, so the browser falls back to the drawn cover
    expect(ui.locator(".book .cover .drawn-title")).to_have_text("Middlemarch")


def test_reading_appearance_is_remembered(ui: Page, server):
    add_first_book(ui)
    ui.click("a[data-tab=more]")
    ui.locator("#appearance-theme [data-value=sepia]").click()
    ui.locator("#appearance-font [data-value=atkinson]").click()
    ui.locator("#appearance-size [data-value=l]").click()
    root = ui.locator("html")
    expect(root).to_have_attribute("data-theme", "sepia")
    ui.reload()
    expect(root).to_have_attribute("data-theme", "sepia")
    expect(root).to_have_attribute("data-font", "atkinson")
    expect(root).to_have_attribute("data-size", "l")
    assert ui.evaluate("getComputedStyle(document.body).backgroundColor") == "rgb(243, 234, 215)"
    assert ui.evaluate("parseFloat(getComputedStyle(document.documentElement).fontSize)") > 19


def test_shelves_fit_a_phone_without_sideways_scroll(ui: Page, server):
    add_first_book(ui)
    for t in ["Dune", "Emma", "Beloved", "Piranesi", "Sapiens"]:
        server.store.create_source(t, shelf="want")
    ui.click("a[data-tab=books]")
    expect(ui.locator("[data-shelf=want] .book")).to_have_count(5)
    assert ui.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")


def test_large_text_on_narrow_phone(browsers, server):
    server.store.create_source("The Dispossessed", author="Ursula K. Le Guin")
    with browsers("chromium").new_context(viewport={"width": 320, "height": 740},
                                         reduced_motion="reduce", service_workers="block") as ctx:
        page = ctx.new_page()
        page.goto(server.url)
        page.evaluate("document.documentElement.dataset.size = 'l'")
        page.locator("#book-list a.book").first.click()
        expect(page.locator("#book-title-h")).to_have_text("The Dispossessed")
        page.evaluate("document.fonts.ready")
        assert page.locator("#book-title-h").evaluate(
            "el => el.offsetWidth === el.closest('.book-head').clientWidth")
        assert page.locator(".book-head button").evaluate_all(
            "els => els.length === 3 && els.every(el => el.offsetHeight >= 44)")
        page.click("a[data-tab=words]")
        search = page.get_by_role("searchbox", name="Search your words")
        expect(search).to_be_visible()
        assert search.evaluate("el => el.offsetWidth === el.closest('.word-filters').clientWidth")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
