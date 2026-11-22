"""The in-app camera: shoot the page without leaving the app.

Chromium is given a fake camera that films a picture of a book page, so the whole path
runs for real: permission, viewfinder, shutter, text recognition, word found. Browsers
without a camera fall back to the system picker, which is tested too. A real phone's
camera can only be checked on a real phone (docs/testing.md).
"""

import base64

import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import add_first_book
from tests.e2e.test_photo import OCR_TIMEOUT, PAGE_TEXT

pytestmark = pytest.mark.e2e

TO_I420 = """async () => {
  const img = document.querySelector('img');
  await img.decode();
  const w = img.naturalWidth & ~1, h = img.naturalHeight & ~1;
  const c = document.createElement('canvas'); c.width = w; c.height = h;
  const g = c.getContext('2d'); g.drawImage(img, 0, 0);
  const px = g.getImageData(0, 0, w, h).data;
  const Y = new Uint8Array(w * h), U = new Uint8Array(w * h / 4), V = new Uint8Array(w * h / 4);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const i = (y * w + x) * 4, r = px[i], gg = px[i + 1], b = px[i + 2];
    Y[y * w + x] = Math.max(0, Math.min(255, 0.299 * r + 0.587 * gg + 0.114 * b));
    if (!(y & 1) && !(x & 1)) {
      const j = (y >> 1) * (w >> 1) + (x >> 1);
      U[j] = Math.max(0, Math.min(255, 128 - 0.168736 * r - 0.331264 * gg + 0.5 * b));
      V[j] = Math.max(0, Math.min(255, 128 + 0.5 * r - 0.418688 * gg - 0.081312 * b));
    }
  }
  const all = new Uint8Array(Y.length + U.length + V.length);
  all.set(Y); all.set(U, Y.length); all.set(V, Y.length + U.length);
  let s = ''; for (let k = 0; k < all.length; k += 0x8000) s += String.fromCharCode(...all.subarray(k, k + 0x8000));
  return { w, h, data: btoa(s) };
}"""


@pytest.fixture(scope="module")
def fake_camera_video(tmp_path_factory, browsers, page_photo):
    """The page photo as a short Y4M video, the format Chromium's fake camera plays."""
    pg = browsers("chromium").new_page()
    png = base64.b64encode(page_photo.read_bytes()).decode()
    pg.set_content(f"<img src='data:image/png;base64,{png}'>")
    frame = pg.evaluate(TO_I420)
    pg.close()
    raw = base64.b64decode(frame["data"])
    path = tmp_path_factory.mktemp("cam") / "page.y4m"
    with open(path, "wb") as f:
        f.write(f"YUV4MPEG2 W{frame['w']} H{frame['h']} F10:1 Ip A1:1 C420jpeg\n".encode())
        for _ in range(10):
            f.write(b"FRAME\n" + raw)
    return path


from tests.e2e.test_photo import page_photo  # noqa: E402,F401  (fixture)


def test_scan_the_page_with_the_in_app_camera(playwright, server, fake_camera_video):
    browser = playwright.chromium.launch(args=[
        "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
        f"--use-file-for-fake-video-capture={fake_camera_video}"])
    try:
        ctx = browser.new_context(**playwright.devices["Pixel 7"], service_workers="block", permissions=["camera"])
        ui = ctx.new_page()
        ui.goto(server.url)
        add_first_book(ui)
        ui.click("#photo-btn")
        expect(ui.locator("#camera")).to_be_visible()
        expect(ui.locator("#camera-shutter")).to_be_enabled(timeout=15000)
        ui.click("#camera-shutter")
        expect(ui.locator("#camera")).to_have_count(0)  # back in the app straight away
        expect(ui.locator("#photo-status")).to_have_text("Tap the word you looked up:", timeout=OCR_TIMEOUT)
        ui.locator(".page-word", has_text="laconic").first.click()
        expect(ui.locator("#sentence")).to_have_value("His reply, when it came, was laconic, almost rude.")
        assert PAGE_TEXT  # same page the camera filmed
    finally:
        browser.close()


def test_camera_refused_offers_a_photo_instead(playwright, server):
    browser = playwright.chromium.launch(args=["--use-fake-device-for-media-stream"])
    try:
        ctx = browser.new_context(**playwright.devices["Pixel 7"], service_workers="block")  # no camera permission
        ui = ctx.new_page()
        ui.goto(server.url)
        add_first_book(ui)
        ui.evaluate("() => { navigator.mediaDevices.getUserMedia = () => "
                    "Promise.reject(Object.assign(new Error('no'), {name: 'NotAllowedError'})); }")
        ui.click("#photo-btn")
        expect(ui.locator("#camera-status")).to_contain_text("Camera access was refused")
        with ui.expect_file_chooser() as chooser:
            ui.click("#camera-gallery")
        assert chooser.value.element.get_attribute("accept") == "image/*"
    finally:
        browser.close()


def test_no_camera_support_opens_the_phone_camera_picker(ui, server):
    add_first_book(ui)
    ui.evaluate("() => { Object.defineProperty(navigator, 'mediaDevices', {value: undefined}); }")
    with ui.expect_file_chooser() as chooser:
        ui.click("#photo-btn")
    el = chooser.value.element
    assert el.get_attribute("capture") == "environment" and el.get_attribute("accept") == "image/*"


def test_closing_the_camera_returns_to_the_form(playwright, server, fake_camera_video):
    browser = playwright.chromium.launch(args=[
        "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
        f"--use-file-for-fake-video-capture={fake_camera_video}"])
    try:
        ui = browser.new_context(service_workers="block", permissions=["camera"]).new_page()
        ui.goto(server.url)
        add_first_book(ui)
        ui.fill("#word", "laconic")
        ui.click("#photo-btn")
        expect(ui.locator("#camera-shutter")).to_be_enabled(timeout=15000)
        ui.click("#camera-close")
        expect(ui.locator("#camera")).to_have_count(0)
        expect(ui.locator("#word")).to_have_value("laconic")
        assert ui.evaluate("document.querySelectorAll('video').length") == 0
    finally:
        browser.close()
