"""Regenerate the README screenshots (docs/media/*.png) with realistic sample data.

    python tools/readme_screenshots.py

Uses the offline test dictionary, so it needs no network.
"""

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from playwright.sync_api import expect, sync_playwright  # noqa: E402

from tests.e2e.conftest import Server  # noqa: E402

MEDIA = ROOT / "docs" / "media"
PAGE = ["Dorothea had long been obdurate about the matter, and her",
        "uncle knew it. Nothing he said ameliorated the gloom of that",
        "house. His reply, when it came, was laconic, almost rude."]


def main() -> None:
    tmp = Path(tempfile.mkdtemp())
    srv = Server(tmp)
    st = srv.store
    book = st.create_source("Middlemarch", "George Eliot")
    other = st.create_source("Dune", "Frank Herbert")
    for t, a, sh in [("Piranesi", "Susanna Clarke", "want"), ("The Remains of the Day", "Kazuo Ishiguro", "want"),
                     ("Beloved", "Toni Morrison", "finished"), ("Pride and Prejudice", "Jane Austen", "finished")]:
        st.create_source(t, a, shelf=sh)
    st.set_current_source(book["id"])
    for w, page, sent, d, src in [
        ("obdurate", "41", "Despite every plea, the old man remained obdurate.", "Stubbornly refusing to change one's opinion or course of action.", book),
        ("ameliorate", "41", "Nothing she said could ameliorate the gloom of that house.", "To make (something bad or unsatisfactory) better.", book),
        ("laconic", "42", "His reply was laconic, almost rude.", "Using very few words.", book),
        ("obdurate", "88", "The desert was obdurate; it gave nothing back.", "Hardened against feelings; unmoved by persuasion or pity.", other),
        ("raison d'être", "43", "Gossip was the village's raison d'être.", "The most important reason or purpose for someone or something's existence.", book),
        ("obdurate", "102", "Her father was obdurate on the question of the marriage.", "Stubbornly refusing to change one's opinion or course of action.", book),
    ]:
        st.save_encounter(word=w, source_id=src["id"], page=page, sentence=sent, sense={"definition": d, "part_of_speech": "adjective"})
    with sync_playwright() as p:
        b = p.chromium.launch()
        shot = b.new_page(viewport={"width": 1000, "height": 420})
        shot.set_content("<body style='margin:0;background:#f3ecdc;padding:40px 50px;font:30px/1.6 Georgia,serif'>" + "<br>".join(PAGE) + "</body>")
        photo = tmp / "page.png"
        shot.screenshot(path=str(photo))
        ctx = b.new_context(viewport={"width": 360, "height": 740}, device_scale_factor=2, is_mobile=True, has_touch=True,
                            service_workers="block")
        pg = ctx.new_page()
        hide = "document.getElementById('toast').hidden = true"
        pg.goto(srv.url + f"#/books/{book['id']}/save")
        pg.set_input_files("#photo-input", str(photo))
        expect(pg.locator("#photo-status")).to_be_visible(timeout=90000)
        pg.locator(".page-word", has_text="laconic").first.click()
        pg.wait_for_selector("#lookup .sense")
        pg.locator("#photo-panel details").evaluate("d => d.open = false")
        pg.evaluate(hide)
        pg.evaluate("document.activeElement.blur()")
        pg.screenshot(path=str(MEDIA / "save.png"))
        pg.goto(srv.url + "#/words/" + str(st.find_word("obdurate")["id"]))
        expect(pg.locator(".encounter").first).to_be_visible()
        pg.screenshot(path=str(MEDIA / "word.png"))
        pg.goto(srv.url + "#/")
        expect(pg.locator("#continue")).to_be_visible()
        pg.screenshot(path=str(MEDIA / "shelves.png"))
        pg.goto(srv.url + f"#/books/{book['id']}")
        expect(pg.locator("#book-words")).to_be_visible()
        pg.screenshot(path=str(MEDIA / "book.png"))
        b.close()
    srv.stop()
    print("wrote", ", ".join(p.name for p in MEDIA.glob("*.png")))


if __name__ == "__main__":
    main()
