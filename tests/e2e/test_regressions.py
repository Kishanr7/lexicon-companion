"""Regression tests for bugs found while testing. One test per fix."""

from playwright.sync_api import Page, expect

import pytest

from tests.e2e.conftest import add_first_book

pytestmark = pytest.mark.e2e


# Bug: tapping Save right after typing the word started a dictionary lookup on blur,
# which pushed the Save button down mid-tap, so the tap (and the error message) was lost.
def test_tapping_save_right_after_typing_the_word_still_submits(ui: Page, server):
    add_first_book(ui)
    ui.click("#save")
    expect(ui.locator("[role=alert]")).to_have_text("Please enter the word.")
    ui.fill("#word", "laconic")
    ui.click("#save")
    expect(ui.locator("[role=alert]")).to_have_text("Please add the sentence where you met it.")
    assert server.store.counts()["encounters"] == 0




# Bug: when the dictionary answered "not found" (or failed) while the user was already
# typing the sentence, the app moved the cursor into "Your meaning", so the rest of the
# sentence was typed into the wrong box.
def test_unknown_word_does_not_steal_focus_from_the_sentence(ui: Page, server):
    add_first_book(ui)
    ui.fill("#word", "snollygoster")
    ui.click("#sentence")  # leaving the word field starts the lookup
    expect(ui.locator("#dict-status")).to_contain_text("Not in the dictionary")
    ui.keyboard.type("The mayor was a snollygoster.")
    expect(ui.locator("#sentence")).to_have_value("The mayor was a snollygoster.")
    expect(ui.locator("#own-meaning")).to_have_value("")



# Bug (bug bash): a word typed with a capital because it began the sentence was saved
# capitalised ("Ameliorated"), unlike the dictionary and the rest of the list.
def test_word_capitalised_at_sentence_start_is_saved_lowercase(ui: Page, server):
    add_first_book(ui)
    ui.fill("#word", "Laconic")
    ui.locator("#word").dispatch_event("change")
    ui.fill("#sentence", "Laconic as ever, he nodded.")
    ui.locator("#dict-senses .sense").first.click()
    ui.click("#save")
    expect(ui.locator("#toast")).to_contain_text("Saved “laconic”")


# Bug (user report after v0.1.0): the button read "Save without a meaning" until a
# meaning was tapped. On a phone the meanings can sit below the keyboard, so it looked
# as if the app could only save words without a meaning.
def test_save_button_does_not_suggest_meanings_are_missing(ui: Page, server):
    add_first_book(ui)
    ui.fill("#word", "laconic")
    ui.locator("#word").dispatch_event("change")
    ui.fill("#sentence", "A laconic reply.")
    expect(ui.locator("#dict-senses .sense").first).to_be_visible()
    expect(ui.locator("#save")).to_have_text("Save word")
    expect(ui.locator("#meaning-hint")).to_contain_text("Tap the meaning that fits")
    ui.locator("#dict-senses .sense").first.click()
    expect(ui.locator("#meaning-hint")).to_be_hidden()


# Bug (found by a flaky test under load): after a save the whole screen was rebuilt
# only after a network round trip, so typing the next word straight away (easy on a
# slow phone connection) was wiped by the fresh, empty form.
def test_typing_right_after_a_save_is_not_wiped(ui: Page, server):
    add_first_book(ui)
    ui.route("**/api/current-source", lambda route: (__import__("time").sleep(1.5), route.continue_()))
    ui.fill("#word", "laconic")
    ui.fill("#sentence", "A laconic reply.")
    ui.click("#save")
    expect(ui.locator("#toast")).to_contain_text("Saved")
    ui.fill("#word", "obdurate")
    ui.fill("#sentence", "He remained obdurate.")
    ui.wait_for_timeout(2000)  # longer than the slowed request
    expect(ui.locator("#word")).to_have_value("obdurate")
    expect(ui.locator("#sentence")).to_have_value("He remained obdurate.")


# Bug (v0.1.6 review): More → About showed "0.1.3", a version string copied into the
# front end and never updated, and said "no accounts" although there are accounts now.
def test_about_shows_the_servers_version_and_current_privacy_note(ui: Page, server):
    from lexicon_companion import __version__

    add_first_book(ui)
    ui.goto(ui.url.split("#")[0] + "#/more")
    expect(ui.get_by_text(f"lexicon-companion {__version__}", exact=True)).to_be_visible()
    expect(ui.locator("main")).not_to_contain_text("no accounts")
    expect(ui.locator("main")).to_contain_text("to find its cover")


# UX (v0.1.6 review): with many meanings, Save sat ~400px below the fold on a phone, so
# after tapping a meaning you had to scroll to find it.
def test_save_stays_on_screen_after_picking_a_meaning_from_a_long_list(ui: Page, server):
    add_first_book(ui)
    ui.fill("#word", "set")
    ui.click("#sentence")
    expect(ui.locator("#dict-senses .sense").first).to_be_visible()
    ui.locator("#dict-senses .sense").nth(1).click()
    box = ui.locator("#save").bounding_box()
    assert box is not None and box["y"] + box["height"] <= ui.viewport_size["height"]


# UX (v0.1.6 review): the book page said "3 words · 6 saved sentences" and then listed
# "Words from this book (6)", counting sentences as words.
def test_book_page_counts_sentences_as_sentences(ui: Page, server):
    add_first_book(ui)
    for sentence in ["He was obdurate.", "Still obdurate."]:
        ui.fill("#word", "obdurate")
        ui.fill("#sentence", sentence)
        if sentence.startswith("Still"):
            ui.click("#save")
            ui.get_by_role("button", name="I don't know").click()
        ui.click("#save")
        expect(ui.locator("#word")).to_have_value("")
    ui.goto(ui.url.split("#")[0] + "#/books/1")
    expect(ui.get_by_role("heading", name="Saved sentences (2)")).to_be_visible()
