"""Render the SVG app icon to the PNG sizes phones need (run after changing icon.svg).

    python tools/make_icons.py
"""

import re
from pathlib import Path

from playwright.sync_api import sync_playwright

ICONS = Path(__file__).resolve().parent.parent / "lexicon_companion" / "static" / "icons"
SIZES = {"icon-192.png": 192, "icon-512.png": 512, "apple-touch-icon.png": 180}


def main() -> None:
    svg = (ICONS / "icon.svg").read_text(encoding="utf-8")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for name, size in SIZES.items():
            page = browser.new_page(viewport={"width": size, "height": size})
            page.set_content(
                f"<style>html,body{{margin:0}}svg{{width:{size}px;height:{size}px;display:block}}</style>{svg}"
            )
            page.screenshot(path=str(ICONS / name), omit_background=True)
            print("wrote", name)
        # Android crops "maskable" icons to a circle or squircle, keeping only the centre
        # 80%, so that variant is full-bleed with the artwork shrunk into the safe zone.
        inner = re.sub(r"<rect[^>]*/>", "", svg.split(">", 1)[1].rsplit("</svg>", 1)[0], count=1)
        bg = re.search(r'<rect[^>]*fill="([^"]+)"', svg).group(1)
        masked = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512"><rect width="512" height="512" fill="{bg}"/>'
            f'<g transform="translate(256 256) scale(.72) translate(-256 -256)">{inner}</g></svg>'
        )
        page = browser.new_page(viewport={"width": 512, "height": 512})
        page.set_content(f"<style>html,body{{margin:0}}svg{{width:512px;height:512px;display:block}}</style>{masked}")
        page.screenshot(path=str(ICONS / "icon-maskable-512.png"))
        print("wrote icon-maskable-512.png")
        browser.close()


if __name__ == "__main__":
    main()
