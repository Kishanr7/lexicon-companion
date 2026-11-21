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
    page.goto(server.url)
    page.wait_for_function("navigator.serviceWorker && navigator.serviceWorker.controller !== null || (location.reload(), false)",
                           timeout=10000)
    ctx.set_offline(True)
    page.reload()
    expect(page.locator("nav.tabs")).to_be_visible()
    ctx.close()


def test_password_sign_in_and_signed_out_saves_wait(browsers, tmp_path):
    from lexicon_companion.auth import Auth
    from tests.e2e.conftest import Server

    srv = Server(tmp_path, auth=Auth("open sesame"))
    try:
        ctx = browsers("chromium").new_context(service_workers="block")
        page = ctx.new_page()
        page.goto(srv.url)
        expect(page.get_by_role("heading", name="Sign in")).to_be_visible()
        page.fill("#password", "wrong")
        page.click("#sign-in")
        expect(page.locator("[role=alert]")).to_have_text("That password isn't right.")
        page.fill("#password", "open sesame")
        page.click("#sign-in")
        add_first_book(page)
        # signed out (e.g. password changed) while a save waits: it is kept, not lost
        ctx.clear_cookies()
        page.fill("#word", "laconic")
        page.fill("#sentence", "A laconic reply.")
        page.click("#save")
        expect(page.locator("#sync-banner")).to_contain_text("waiting to sync")
        assert srv.store.counts()["encounters"] == 0
        page.reload()
        page.fill("#password", "open sesame")
        page.click("#sign-in")
        expect(page.locator("#sync-banner")).to_be_hidden()
        assert srv.store.counts()["encounters"] == 1
        ctx.close()
    finally:
        srv.stop()
