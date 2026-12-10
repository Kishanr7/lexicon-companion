"""End-to-end tests for a phone that loses its connection while saving."""

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.conftest import add_first_book

pytestmark = pytest.mark.e2e


def test_offline_save_waits_and_syncs(ui: Page, server):
    add_first_book(ui)
    ui.context.set_offline(True)
    ui.fill("#word", "laconic")
    ui.fill("#sentence", "A laconic reply.")
    ui.click("#save")
    expect(ui.locator("#toast")).to_contain_text("Saved on this phone")
    expect(ui.locator("#sync-banner")).to_contain_text("1 save is on this phone")
    assert server.store.counts()["encounters"] == 0
    ui.context.set_offline(False)
    ui.evaluate("window.dispatchEvent(new Event('online'))")
    expect(ui.locator("#sync-banner")).to_be_hidden()
    assert server.store.counts()["encounters"] == 1
    expect(ui.locator("#recent")).to_contain_text("laconic")


def test_save_that_server_refuses_is_kept_for_the_user(ui: Page, server):
    add_first_book(ui)
    ui.context.set_offline(True)
    ui.fill("#word", "laconic")
    ui.fill("#sentence", "A laconic reply.")
    ui.click("#save")
    expect(ui.locator("#toast")).to_contain_text("Saved on this phone")
    for s in server.store.list_sources():  # the book disappears before the phone reconnects
        server.store.delete_source(s["id"])
    ui.context.set_offline(False)
    ui.evaluate("window.dispatchEvent(new Event('online'))")
    expect(ui.locator("#sync-banner")).to_contain_text("needs your attention")
    ui.click("#sync-banner a")
    expect(ui.locator("#sync")).to_contain_text("Not saved: That book no longer exists.")


def test_app_works_offline_after_first_visit(browser, server):
    ctx = browser.new_context(service_workers="allow")
    page = ctx.new_page()
    page.goto(server.url + "/api/ping")
    page.evaluate("Promise.all([caches.open('another-app'), caches.open('lexicon-shell-vold')])")
    page.goto(server.url)
    page.wait_for_function("navigator.serviceWorker.controller !== null", timeout=10000)
    assert page.evaluate("caches.has('another-app')")
    assert not page.evaluate("caches.has('lexicon-shell-vold')")
    ctx.set_offline(True)
    page.reload()
    expect(page.locator("nav.tabs")).to_be_visible()
    ctx.close()


def test_storage_full_keeps_form_offline_and_can_retry_online(ui: Page, server):
    add_first_book(ui)
    ui.evaluate("""() => {
        const write = Storage.prototype.setItem;
        Storage.prototype.setItem = function(key, value) {
            if (key === "lc.outbox.v1") throw new DOMException("Full", "QuotaExceededError");
            return write.call(this, key, value);
        };
    }""")
    ui.context.set_offline(True)
    ui.fill("#word", "laconic")
    ui.fill("#sentence", "A laconic reply.")
    ui.click("#save")
    expect(ui.get_by_text("Keep this form open", exact=False)).to_be_visible()
    expect(ui.locator("#sentence")).to_have_value("A laconic reply.")
    ui.context.set_offline(False)
    ui.click("#save")
    expect(ui.locator("#word")).to_have_value("")
    assert server.store.counts()["encounters"] == 1
