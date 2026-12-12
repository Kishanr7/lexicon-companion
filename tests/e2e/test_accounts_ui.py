"""Accounts in the real UI: setup, invites, separate shelves, saves that wait for sign-in."""

import pytest
from playwright.sync_api import expect

from lexicon_companion.accounts import Accounts
from tests.e2e.conftest import Server, add_first_book

pytestmark = pytest.mark.e2e
PW = "a long enough password"


@pytest.fixture
def multi(tmp_path):
    srv = Server(tmp_path, accounts=Accounts(tmp_path / "accounts.sqlite", setup_code="code-123"))
    yield srv
    srv.stop()


def sign_up(page, heading, username, code=None):
    expect(page.get_by_role("heading", name=heading)).to_be_visible()
    page.fill("#username", username)
    page.fill("#password", PW)
    if code:
        page.fill("#setup-code", code)
    page.click("#sign-in")


def test_setup_invite_join_and_separate_shelves(browsers, multi):
    admin = browsers("chromium").new_context(service_workers="block").new_page()
    admin.on("dialog", lambda d: d.accept())
    admin.goto(multi.url)
    sign_up(admin, "Set up Lexicon", "kishan", code="code-123")
    add_first_book(admin, title="Middlemarch")
    admin.click("a[data-tab=more]")
    expect(admin.locator("#me")).to_have_text("kishan")
    admin.click("#new-invite")
    link = admin.locator("#invite-link input").input_value()
    assert "/#/join/" in link

    friend_ctx = browsers("chromium").new_context(service_workers="block")
    friend = friend_ctx.new_page()
    friend.goto(link)
    sign_up(friend, "Join Lexicon", "friend")
    expect(friend.get_by_role("heading", name="What are you reading?")).to_be_visible()  # empty shelves
    add_first_book(friend, title="Dune")
    friend.click("a[data-tab=books]")
    expect(friend.locator("#book-list")).not_to_contain_text("Middlemarch")

    friend.goto(link)  # the invite only works once
    expect(friend.locator(".empty")).to_contain_text("expired or was already used")

    # signed out while a save waits: it's kept, and sent after signing back in
    friend.goto(multi.url + "#/save")
    expect(friend.locator("#current-book")).to_have_text("Dune")
    friend_ctx.clear_cookies()
    friend.fill("#word", "laconic")
    friend.fill("#sentence", "A laconic reply.")
    friend.click("#save")
    expect(friend.locator("#sync-banner")).to_contain_text("waiting to sync")
    friend.reload()
    expect(friend.get_by_role("heading", name="Sign in")).to_be_visible()
    friend.fill("#username", "friend")
    friend.fill("#password", PW)
    friend.click("#sign-in")
    expect(friend.locator("#sync-banner")).to_be_hidden()
    friend.click("a[data-tab=words]")
    expect(friend.locator("#word-list")).to_contain_text("laconic")


def test_wrong_password_and_setup_code_are_explained(browsers, multi):
    page = browsers("chromium").new_context(service_workers="block").new_page()
    page.goto(multi.url)
    sign_up(page, "Set up Lexicon", "kishan", code="wrong")
    expect(page.locator("[role=alert]")).to_contain_text("setup code isn't right")
    page.fill("#setup-code", "code-123")
    page.click("#sign-in")
    expect(page.get_by_role("heading", name="What are you reading?")).to_be_visible()
    page.click("a[data-tab=more]")
    page.click("#sign-out")
    page.fill("#username", "kishan")
    page.fill("#password", "not the password")
    page.click("#sign-in")
    expect(page.locator("[role=alert]")).to_have_text("That username or password isn't right.")


# UX (v0.1.6 review): the setup and sign-in screens showed the Shelves/Save/Words/More
# tabs, which only bounced back to the same screen.
def test_sign_in_screens_hide_the_tabs(browsers, multi):
    page = browsers("chromium").new_context(service_workers="block").new_page()
    page.goto(multi.url)
    expect(page.get_by_role("heading", name="Set up Lexicon")).to_be_visible()
    expect(page.locator("nav.tabs")).to_be_hidden()
    sign_up(page, "Set up Lexicon", "kish", code="code-123")
    add_first_book(page)
    expect(page.locator("nav.tabs")).to_be_visible()


def test_switching_readers_hides_pending_saves_and_drafts(browsers, multi):
    ctx = browsers("chromium").new_context(service_workers="block")
    page = ctx.new_page()
    page.goto(multi.url)
    sign_up(page, "Set up Lexicon", "first", code="code-123")
    add_first_book(page)
    page.fill("#sentence", "A private draft.")
    page.click("a[data-tab=more]")
    page.click("#new-invite")
    link = page.locator("#invite-link input").input_value()
    page.evaluate("""() => localStorage.setItem('lc.outbox.v1', JSON.stringify([{
        user: JSON.parse(localStorage.getItem('lc.user')), payload: {word: 'private', sentence: 'A private sentence.', source_id: 1},
        error: 'Needs attention'
    }]))""")
    page.click("#sign-out")
    expect(page.get_by_role("heading", name="Sign in", exact=True)).to_be_visible()
    page.goto(link)
    sign_up(page, "Join Lexicon", "second")
    add_first_book(page, title="Another book")
    expect(page.locator("#sentence")).to_have_value("")
    expect(page.locator("#sync-banner")).to_be_hidden()
    page.click("a[data-tab=more]")
    expect(page.locator("#sync")).to_be_empty()
    assert page.evaluate("JSON.parse(localStorage.getItem('lc.outbox.v1')).length") == 1
    ctx.close()


def test_waiting_save_is_private_and_syncs_when_owner_returns(browsers, multi):
    ctx = browsers("chromium").new_context(service_workers="block")
    page = ctx.new_page()
    try:
        page.goto(multi.url)
        sign_up(page, "Set up Lexicon", "first", code="code-123")
        add_first_book(page)
        page.click("a[data-tab=more]")
        page.click("#new-invite")
        link = page.locator("#invite-link input").input_value()
        page.click("a[data-tab=capture]")
        # The book request succeeds but the encounter cannot reach the server.
        page.route("**/api/encounters", lambda route: route.abort())
        page.fill("#word", "laconic")
        page.fill("#sentence", "A private laconic reply.")
        page.click("#save")
        expect(page.locator("#sync-banner")).to_contain_text("waiting to sync")
        page.click("a[data-tab=more]")
        expect(page.locator("#sync")).to_contain_text("A private laconic reply.")
        page.click("#sign-out")
        expect(page.get_by_role("heading", name="Sign in", exact=True)).to_be_visible()
        expect(page.locator("#sync-banner")).to_be_hidden()

        page.unroute("**/api/encounters")
        page.goto(link)
        sign_up(page, "Join Lexicon", "second")
        add_first_book(page, title="Another book")
        expect(page.locator("#recent")).not_to_contain_text("laconic")
        expect(page.locator("#sync-banner")).to_be_hidden()
        page.click("a[data-tab=more]")
        expect(page.locator("#sync")).to_be_empty()
        assert page.evaluate("JSON.parse(localStorage.getItem('lc.outbox.v1')).length") == 1
        page.click("#sign-out")
        sign_up(page, "Sign in", "first")
        page.click("a[data-tab=words]")
        expect(page.locator("#word-list")).to_contain_text("laconic")
        assert page.evaluate("JSON.parse(localStorage.getItem('lc.outbox.v1')).length") == 0
    finally:
        ctx.close()
