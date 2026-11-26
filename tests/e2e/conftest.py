"""Shared fixtures for end-to-end tests: a real server and Chromium at phone and desktop sizes."""

import csv
import os
import io
import re
import socket
import threading
import time

import pytest
import uvicorn
from playwright.sync_api import Page, expect

from lexicon_companion.api import create_app
from lexicon_companion.store import Store
from tests.conftest import FIXTURE_DICT

S1 = "Despite every plea, the old man remained obdurate."


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    def __init__(self, tmp_path, accounts=None):
        self.store = None if accounts else Store(tmp_path / "e2e.sqlite")
        self.port = free_port()
        self.app = create_app(self.store, f"fixture:{FIXTURE_DICT}", accounts=accounts,
                              hindi_dictionary=f"fixture:{FIXTURE_DICT.parent / 'hindi.json'}")
        config = uvicorn.Config(self.app, port=self.port, log_level="warning")
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        for _ in range(100):
            if self.server.started:
                break
            time.sleep(0.05)
        self.url = f"http://localhost:{self.port}"

    def stop(self):
        self.server.should_exit = True
        self.thread.join(5)


@pytest.fixture
def server(tmp_path):
    s = Server(tmp_path)
    yield s
    s.stop()


# Every UI test runs on each of these: the three browser engines (Chromium = Chrome,
# Edge, Android; WebKit = Safari on iPhone and Mac; Gecko = Firefox) with real device
# profiles (screen size, pixel ratio, touch, user agent). CI runs them on Linux,
# Windows and macOS. Emulation is not a real phone: see docs/testing.md.
PLATFORMS = {
    "android-chrome": ("chromium", "Pixel 7"),
    "iphone-safari": ("webkit", "iPhone 14"),
    "desktop-chrome": ("chromium", None),
    "mac-safari": ("webkit", "Desktop Safari"),
    "desktop-firefox": ("firefox", None),
}


@pytest.fixture(scope="session")
def browsers(playwright):
    launched = {}

    def get(engine):
        if engine not in launched:
            try:
                launched[engine] = getattr(playwright, engine).launch()
            except Exception as exc:
                # Some local machines block a browser (e.g. Windows Smart App Control
                # refusing Playwright's Firefox). Skip locally; CI must run every engine.
                if os.environ.get("CI"):
                    raise
                launched[engine] = exc
        if isinstance(launched[engine], Exception):
            pytest.skip(f"{engine} could not start on this machine: {str(launched[engine]).splitlines()[0]}")
        return launched[engine]

    yield get
    for b in launched.values():
        if not isinstance(b, Exception):
            b.close()


@pytest.fixture(params=list(PLATFORMS))
def ui(request, browsers, playwright, server):
    engine, device = PLATFORMS[request.param]
    options = dict(playwright.devices[device]) if device else {"viewport": {"width": 1280, "height": 800}}
    ctx = browsers(engine).new_context(**options, service_workers="block")
    ctx.set_default_timeout(10000)
    page = ctx.new_page()
    page.on("dialog", lambda d: d.accept())
    page.goto(server.url)
    yield page
    ctx.close()


def add_first_book(page: Page, title="Middlemarch", author="George Eliot"):
    expect(page.get_by_role("heading", name="What are you reading?")).to_be_visible()
    page.fill("#book-title", title)
    page.fill("#book-author", author)
    page.get_by_role("button", name="Start reading").click()
    expect(page.locator("#current-book")).to_have_text(title)


def capture(page: Page, word, sentence, page_no="41", pick=None, own=None):
    page.fill("#word", word)
    page.fill("#page", page_no)
    page.fill("#sentence", sentence)
    page.locator("#word").dispatch_event("change")
    if pick is not None:
        page.locator("#dict-senses .sense").nth(pick).click()
    if own is not None:
        if not page.locator("#own-meaning").is_visible():
            page.click("#write-own")
        page.fill("#own-meaning", own)
    page.click("#save")


def no_horizontal_scroll(page: Page):
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")


