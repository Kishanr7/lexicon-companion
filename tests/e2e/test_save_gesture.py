"""A dictionary response arriving between pointer-down and click must preserve the save."""
from playwright.sync_api import expect

from tests.e2e.conftest import add_first_book


def test_dictionary_response_during_save_gesture(ui, server):
    add_first_book(ui)
    held = []
    ui.route("**/api/lookup", lambda route: held.append(route))
    ui.fill("#word", "laconic")
    with ui.expect_request(lambda r: r.url.endswith("/api/lookup")):
        ui.fill("#sentence", "A laconic reply.")
        ui.locator("#word").dispatch_event("change")
    assert held[0].request.method == "POST"
    expect(ui.locator("#lookup")).to_contain_text("Looking up")
    button = ui.locator("#save")
    button.scroll_into_view_if_needed()
    box = button.bounding_box()
    ui.mouse.move(box["x"] + box["width"]/2, box["y"] + box["height"]/2)
    ui.mouse.down()
    with ui.expect_response(lambda r: r.url.endswith("/api/lookup")):
        held[0].continue_()
    ui.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    expect(ui.locator("#dict-senses")).to_have_count(0)
    ui.mouse.up()
    expect(ui.locator("#word")).to_have_value("")
    assert server.store.counts()["encounters"] == 1
