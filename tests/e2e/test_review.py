import pytest
from playwright.sync_api import expect

from tests.e2e.test_accounts_ui import add_first_book, multi, sign_up

pytestmark = pytest.mark.e2e


def seed(server, lang="en", word="résumé", sentence="Read the résumé."):
    book = server.store.create_source("Reader", language=lang)
    return server.store.save_encounter(source_id=book["id"], word=word, sentence=sentence,
                                       page="12", sense={"definition": "a summary"})


def test_meaning_and_cloze_share_one_schedule(ui, server):
    seed(server)
    ui.get_by_role("link", name="Review", exact=True).click()
    expect(ui.locator("#review-mode")).to_have_value("meaning")
    expect(ui.locator("mark")).to_have_text("résumé")
    expect(ui.locator("main")).to_contain_text("on p.12 of Reader")
    expect(ui.locator("main")).not_to_contain_text("a summary")
    ui.get_by_role("button", name="Show answer").click()
    expect(ui.get_by_role("alert")).to_contain_text("Enter a guess")
    ui.fill("#recall-guess", "a quick account")
    ui.reload()
    expect(ui.locator("#recall-guess")).to_have_value("a quick account")
    ui.get_by_role("button", name="Show answer").click()
    expect(ui.locator("main")).to_contain_text("a summary")
    ui.reload()
    expect(ui.locator("main")).to_contain_text("a quick account")
    ui.get_by_role("button", name="Practice again").click()
    ui.select_option("#review-mode", "cloze")
    expect(ui.locator("main")).to_contain_text("Read the _____.")
    ui.fill("#recall-guess", "RESUMES")
    ui.get_by_role("button", name="Show answer").click()
    expect(ui.locator("main")).to_contain_text("Correct match")
    ui.get_by_role("button", name="Remembered").dblclick()
    expect(ui.get_by_role("heading", name="Set complete")).to_be_visible()
    ui.reload()
    expect(ui.locator("#review-mode")).to_have_value("cloze")
    data = server.store.export_all()
    assert [g["self_grade"] for g in data["guesses"]] == [0, 1]
    assert data["words"][0]["review_revision"] == 2


@pytest.mark.parametrize(("lang","word","sentence"), [("hi","किताबें","तीन किताबें।"), ("ur","کتابیں","یہ کتابیں ہیں۔")])
def test_scripts_offline_and_reconnect(browsers, server, lang, word, sentence):
    seed(server, lang, word, sentence)
    ctx = browsers("chromium").new_context(viewport={"width":360,"height":740}, service_workers="allow")
    try:
        page = ctx.new_page()
        page.goto(server.url + "/#/review")
        page.wait_for_function("!!navigator.serviceWorker.controller")
        expect(page.locator("mark")).to_have_text(word)
        assert page.locator(".tabs a").count() == 5
        assert page.evaluate("document.documentElement.scrollWidth <= 360")
        assert min(page.locator(".tabs a").evaluate_all("els => els.map(e => e.getBoundingClientRect().width)")) >= 44
        # Keep the API unreachable even if Chromium briefly reports online when
        # reloading the service-worker shell. Asset requests still use the real cache.
        ctx.route("**/api/**", lambda route: route.abort("internetdisconnected"))
        ctx.set_offline(True)
        page.wait_for_function("!navigator.onLine")
        page.get_by_role("button", name="I don't know").click()
        page.get_by_role("button", name="Practice again").click()
        page.select_option("#review-mode", "cloze")
        page.reload()
        expect(page.locator("main")).to_contain_text(sentence.replace(word, "_____"))
        if lang == "ur":
            expect(page.locator("#recall-guess")).to_have_attribute("dir", "rtl")
            expect(page.locator(".sentence")).to_have_attribute("dir", "rtl")
        page.fill("#recall-guess", word)
        page.get_by_role("button", name="Show answer").click()
        expect(page.locator("main")).to_contain_text("Correct match")
        page.get_by_role("button", name="Remembered").click()
        assert server.store.export_all()["guesses"] == []
        ctx.unroute("**/api/**")
        ctx.set_offline(False)
        page.evaluate("window.dispatchEvent(new Event('online'))")
        page.wait_for_function("JSON.parse(localStorage.getItem('lc.recall.v1:null')).queue.length === 0")
        assert [g["self_grade"] for g in server.store.export_all()["guesses"]] == [0,1]
    finally:
        ctx.close()


def test_deleted_card_reconciles_on_reconnect(ui, server):
    saved = seed(server)
    ui.goto(server.url + "/#/review")
    expect(ui.locator("#recall-guess")).to_be_visible()
    ui.context.set_offline(True)
    ui.get_by_role("button", name="I don't know").click()
    ui.get_by_role("button", name="Remembered").click()
    server.store.delete_word(saved["word"]["id"])
    ui.context.set_offline(False)
    ui.evaluate("window.dispatchEvent(new Event('online'))")
    expect(ui.locator("main")).to_contain_text("deleted")
    assert server.store.export_all()["guesses"] == []


def test_review_preferences_and_queued_guesses_are_private(browsers, multi):
    with browsers("chromium").new_context(service_workers="block") as ctx:
        page = ctx.new_page()
        page.goto(multi.url)
        sign_up(page, "Set up Lexicon", "first", code="code-123")
        add_first_book(page)
        page.fill("#word", "private")
        page.fill("#sentence", "A private entry.")
        page.click("#save")
        expect(page.locator("#word")).to_have_value("")
        page.click("a[data-tab=more]")
        page.click("#new-invite")
        link = page.locator("#invite-link input").input_value()
        page.click("a[data-tab=review]")
        page.select_option("#review-mode", "cloze")
        page.route("**/api/review/*/guesses", lambda route: route.abort())
        page.fill("#recall-guess", "my private guess")
        page.get_by_role("button", name="Show answer").click()
        expect(page.locator("main")).to_contain_text("my private guess")
        page.click("a[data-tab=more]")
        page.click("#sign-out")
        expect(page.get_by_role("heading", name="Sign in", exact=True)).to_be_visible()
        page.goto(link)
        sign_up(page, "Join Lexicon", "second")
        expect(page.get_by_role("heading", name="What are you reading?")).to_be_visible()
        page.click("a[data-tab=review]")
        expect(page.locator("#review-mode")).to_have_value("meaning")
        expect(page.locator("main")).not_to_contain_text("private")
        expect(page.locator("main")).to_contain_text("Nothing due today")
        page.click("a[data-tab=more]")
        page.click("#sign-out")
        page.unroute("**/api/review/*/guesses")
        sign_up(page, "Sign in", "first")
        page.click("a[data-tab=review]")
        expect(page.locator("#review-mode")).to_have_value("cloze")
        expect(page.locator("main")).to_contain_text("my private guess")


@pytest.mark.parametrize("reviewed", [False, True])
def test_repeat_capture_offline(browsers, server, reviewed):
    with browsers("chromium").new_context(service_workers="block") as ctx:
        page = ctx.new_page()
        page.goto(server.url)
        add_first_book(page)
        ctx.set_offline(not reviewed)
        page.fill("#word", "river")
        page.fill("#sentence", "The river flows.")
        page.click("#save")
        expect(page.locator("#word")).to_have_value("")
        if reviewed:
            page.click("a[data-tab=review]")
            page.fill("#recall-guess", "meaning")
            page.get_by_role("button", name="Show answer").click()
            with page.expect_response(lambda r: r.url.endswith("/api/review/1")):
                page.get_by_role("button", name="Remembered").click()
            page.goto(server.url + "/#/save")
            expect(page.locator("#word")).to_be_visible()
            ctx.set_offline(True)
        page.fill("#word", "river")
        page.fill("#sentence", "A wide river.")
        page.click("#save")
        expect(page.locator("#recall-guess")).to_be_visible()
        expect(page.locator("main")).to_contain_text("The river flows.")
        page.fill("#recall-guess", "stream")
        page.get_by_role("button", name="Show answer").click()
        page.click("#save")
        expect(page.locator("#word")).to_have_value("")
        ctx.set_offline(False)
        page.evaluate("window.dispatchEvent(new Event('online'))")
        page.wait_for_function("""JSON.parse(localStorage.getItem('lc.recall.v1:null')).queue.length === 0
            && !JSON.parse(localStorage.getItem('lc.outbox.v1')).length""")
        data = server.store.export_all()
        assert len(data["encounters"]) == 2
        assert data["guesses"][-1]["guess"] == "stream"
        assert data["guesses"][-1]["encounter_id"] == data["encounters"][0]["id"]
