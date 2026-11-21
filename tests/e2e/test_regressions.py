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



