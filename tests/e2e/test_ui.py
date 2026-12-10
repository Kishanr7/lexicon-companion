"""End-to-end tests: drive the real UI in Chromium at phone and desktop sizes."""

import csv
import io
import re
import time

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.conftest import S1, add_first_book, capture, no_horizontal_scroll

pytestmark = pytest.mark.e2e


# -- user stories ------------------------------------------------------------------------

def test_first_run_save_a_word_and_see_it_everywhere(ui: Page, server):
    no_horizontal_scroll(ui)
    add_first_book(ui)
    capture(ui, "Obdurate", S1, pick=1)
    expect(ui.locator("#toast")).to_contain_text("Saved “obdurate”")
    expect(ui.locator("#recent")).to_contain_text("Hardened against feelings")
    expect(ui.locator("#page")).to_have_value("41")  # page is kept for the next word
    expect(ui.locator("#word")).to_have_value("")
    ui.locator("#recent a.item").first.click()
    expect(ui.locator("#headword")).to_have_text("obdurate")
    expect(ui.locator(".encounter mark")).to_have_text("obdurate")
    expect(ui.locator(".encounter")).to_contain_text("p.41 of Middlemarch")
    expect(ui.locator("#meanings")).to_contain_text("Hardened against feelings")
    no_horizontal_scroll(ui)
    ui.click("a[data-tab=books]")
    expect(ui.locator("#book-list")).to_contain_text("1 word")
    ui.locator("#book-list a.book").first.click()
    expect(ui.locator("#book-words")).to_contain_text("obdurate")
    assert server.store.counts() == {"sources": 1, "words": 1, "encounters": 1}


def test_resaving_a_known_word_shows_where_it_was_met(ui: Page, server):
    add_first_book(ui)
    capture(ui, "obdurate", S1, pick=0)
    expect(ui.locator("#toast")).to_contain_text("Saved")
    ui.fill("#word", "OBDURATE.")
    ui.locator("#word").dispatch_event("change")
    expect(ui.locator("#met-before")).to_contain_text("p.41 of Middlemarch")
    expect(ui.locator("#lookup .sense")).to_have_count(0)
    ui.fill("#recall-guess", "stubborn")
    ui.get_by_role("button", name="Show answer").click()
    expect(ui.locator("#lookup")).to_contain_text("Your guess")
    ui.locator("#lookup .sense").first.click()  # the meaning chosen before
    ui.fill("#page", "88")
    ui.fill("#sentence", "She was obdurate in her refusal.")
    ui.click("#save")
    expect(ui.locator("#toast")).to_contain_text("Met before: p.41 of Middlemarch")
    assert server.store.counts()["words"] == 1 and server.store.counts()["encounters"] == 2


def test_unknown_word_opens_own_meaning(ui: Page, server):
    add_first_book(ui)
    ui.fill("#word", "snollygoster")
    ui.locator("#word").dispatch_event("change")
    expect(ui.locator("#dict-status")).to_contain_text("Not in the dictionary")
    expect(ui.locator("#own-meaning")).to_be_visible()
    ui.fill("#own-meaning", "A shrewd, unprincipled person")
    ui.fill("#sentence", "The mayor was a snollygoster.")
    ui.click("#save")
    expect(ui.locator("#recent")).to_contain_text("A shrewd, unprincipled person")


def test_dictionary_failure_still_saves(ui: Page, server):
    add_first_book(ui)
    ui.fill("#word", "flaky")
    ui.locator("#word").dispatch_event("change")
    expect(ui.locator("#dict-status")).to_contain_text("Couldn't reach the dictionary")
    ui.fill("#sentence", "The flaky crust.")
    expect(ui.locator("#save")).to_have_text("Save word")
    expect(ui.locator("#meaning-hint")).to_contain_text("save now and add it later")
    ui.click("#save")
    expect(ui.locator("#recent")).to_contain_text("No meaning chosen yet")
    assert server.store.counts()["encounters"] == 1


def test_inflected_form_can_join_the_saved_word(ui: Page, server):
    add_first_book(ui)
    capture(ui, "ameliorate", "Nothing could ameliorate it.", pick=0)
    expect(ui.locator("#toast")).to_contain_text("Saved")
    ui.fill("#word", "ameliorated")
    ui.locator("#word").dispatch_event("change")
    expect(ui.locator("#link-similar")).to_be_visible()
    expect(ui.locator("#dict-senses")).to_have_count(0)
    ui.click("#link-similar")
    ui.get_by_role("button", name="I don't know").click()
    expect(ui.locator("#link-similar")).to_contain_text("Adding to")
    ui.fill("#sentence", "Rest ameliorated his mood.")
    ui.click("#save")
    expect(ui.locator("#toast")).to_contain_text("Saved “ameliorate”")
    assert server.store.counts()["words"] == 1


def test_switch_books(ui: Page, server):
    add_first_book(ui)
    ui.click("a[data-tab=books]")
    ui.click("#new-book")
    ui.fill("#book-title", "Dune")
    ui.get_by_role("button", name="Add and start reading").click()
    expect(ui.locator("#current-book")).to_have_text("Dune")
    ui.click("#change-book")
    ui.locator("#book-picker .sense", has_text="Middlemarch").click()
    expect(ui.locator("#current-book")).to_have_text("Middlemarch")


# -- edit and delete ---------------------------------------------------------------------

def test_edit_and_delete_encounter_word_and_book(ui: Page, server):
    add_first_book(ui)
    capture(ui, "obdurate", S1, pick=0)
    expect(ui.locator("#toast")).to_contain_text("Saved")
    capture(ui, "laconic", "A laconic reply.", pick=0)
    expect(ui.locator("#recent")).to_contain_text("laconic")
    ui.locator("#recent a.item", has_text="obdurate").click()
    ui.click(".edit-encounter")
    ui.fill("#edit-sentence", "He stayed obdurate.")
    ui.fill("#edit-page", "42")
    ui.get_by_role("button", name="Save", exact=True).click()
    expect(ui.locator(".encounter")).to_contain_text("He stayed obdurate.")
    expect(ui.locator(".encounter")).to_contain_text("p.42")
    ui.click(".delete-encounter")  # the last one: takes the word with it
    expect(ui).to_have_url(re.compile(r"#/words$"))
    expect(ui.locator("#word-list")).not_to_contain_text("obdurate")
    ui.click("a[data-tab=books]")
    ui.locator("#book-list a.book").first.click()
    ui.get_by_text("Manage this book").click()
    ui.click("#delete-book")
    expect(ui.locator("#book-list")).to_contain_text("No books yet")
    assert server.store.counts() == {"sources": 0, "words": 0, "encounters": 0}


# -- failure paths and phone realities ----------------------------------------------------

def test_double_tap_saves_once(ui: Page, server):
    add_first_book(ui)
    ui.fill("#word", "laconic")
    ui.fill("#sentence", "A laconic reply.")
    ui.locator("#save").dblclick()
    expect(ui.locator("#toast")).to_contain_text("Saved")
    time.sleep(0.5)
    assert server.store.counts()["encounters"] == 1


def test_refresh_mid_flow_keeps_the_draft(ui: Page, server):
    add_first_book(ui)
    ui.fill("#word", "laconic")
    ui.fill("#page", "12")
    ui.fill("#sentence", "A laconic reply.")
    ui.reload()
    expect(ui.locator("#word")).to_have_value("laconic")
    expect(ui.locator("#sentence")).to_have_value("A laconic reply.")
    ui.click("a[data-tab=words]")
    ui.go_back()
    expect(ui.locator("#word")).to_have_value("laconic")


def test_export_csv_downloads_everything(ui: Page, server):
    add_first_book(ui, title='The "Quoted", Book')
    capture(ui, "raison d’être", "“It was her raison d’être,” she said,\nquietly.", own="Reason for being; the purpose")
    expect(ui.locator("#toast")).to_contain_text("Saved")
    ui.click("a[data-tab=more]")
    with ui.expect_download() as dl:
        ui.click("#export-csv")
    data = open(dl.value.path(), encoding="utf-8-sig").read()
    rows = list(csv.DictReader(io.StringIO(data)))
    assert rows[0]["word"] == "raison d'être"
    assert rows[0]["book"] == 'The "Quoted", Book'
    assert rows[0]["sentence"].startswith("“It was her raison d’être,”")


def test_words_list_search(ui: Page, server):
    add_first_book(ui)
    expect(ui.locator("#current-book")).to_be_visible()
    ui.click("a[data-tab=words]")
    expect(ui.locator("#word-list")).to_contain_text("No words yet")
    for w in ["obdurate", "laconic"]:
        server.store.save_encounter(word=w, source_id=server.store.list_sources()[0]["id"], sentence=f"A {w} one.")
    ui.reload()
    expect(ui.locator("#word-count")).to_have_text("2 words")
    ui.fill("#word-search", "LAC")
    expect(ui.locator("#word-list a")).to_have_count(1)
    expect(ui.locator("#word-list")).to_contain_text("laconic")


def test_pasted_html_is_shown_as_text_not_run(ui: Page, server):
    add_first_book(ui, title="<img src=x onerror=alert(1)>")
    ui.fill("#word", "laconic")
    ui.fill("#sentence", "<script>window.pwned=1</script> a laconic reply")
    ui.click("#save")
    expect(ui.locator("#recent")).to_be_visible()
    expect(ui.locator("#current-book")).to_have_text("<img src=x onerror=alert(1)>")
    assert ui.evaluate("window.pwned") is None


def test_saving_several_words_in_a_row(ui: Page, server):
    add_first_book(ui)
    for word, sentence in [("obdurate", "He remained obdurate."), ("Ameliorated", "Nothing ameliorated it."),
                           ("laconic", "A laconic reply.")]:
        ui.fill("#word", word)
        ui.fill("#page", "41")
        ui.locator("#word").dispatch_event("change")
        ui.fill("#sentence", sentence)
        ui.wait_for_selector("#lookup .sense")
        ui.click("#save")
        expect(ui.locator("#recent")).to_contain_text(word.lower()[:8])
        expect(ui.locator("#word")).to_have_value("")
    assert server.store.counts()["encounters"] == 3
