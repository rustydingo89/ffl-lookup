#!/usr/bin/env python3
"""Capture the README screenshots and GIF from the web tool running on the synthetic demo data.

    ffl-lookup --data-dir /tmp/ffl-demo demo
    ffl-lookup --data-dir /tmp/ffl-demo/demo serve --port 8082 &
    pip install playwright pillow && python tools/make_screenshots.py http://127.0.0.1:8082

Everything on screen is made up: dealers marked "(DEMO)", fake ZIPs, fake states YY and ZZ.
"""

import io
import sys
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8082"
OUT = Path(__file__).resolve().parent.parent / ".github" / "screenshots"


def snap(page, name=None, height=760, width=920):
    page.set_viewport_size({"width": width, "height": height})
    png = page.screenshot()
    if name:
        (OUT / name).write_bytes(png)
    return Image.open(io.BytesIO(png)).convert("RGB")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    frames = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        page = browser.new_context(color_scheme="light", device_scale_factor=1).new_page()
        page.goto(BASE)
        page.wait_for_function(
            "document.getElementById('pill').textContent.indexOf('licensees') > 0"
        )
        frames += [snap(page)] * 3

        page.fill("#q", "pretend armry mockfrd")
        frames += [snap(page)] * 2
        page.click("[data-for='search radius'] button.go")
        page.wait_for_selector(".card")
        page.wait_for_timeout(200)
        snap(page, "web-search.png", 900)
        frames += [snap(page)] * 5

        page.click("[data-mode=radius]")
        page.fill("#zip", "00144")
        page.check("#transfer")
        page.click("[data-for='search radius'] button.go")
        page.wait_for_selector(".card .dist")
        page.wait_for_timeout(200)
        snap(page, "web-radius.png", 900)
        frames += [snap(page)] * 5

        page.click("[data-mode=license]")
        page.fill("#license", "FFL# 9\u201304\u2013052\u201301\u20139Z\u201300001")
        page.click("[data-for='license'] button.go")
        page.wait_for_selector(".panel.ok")
        page.wait_for_timeout(200)
        snap(page, "web-license.png", 900)
        frames += [snap(page)] * 5

        page.fill("#license", "9-1-2-3")
        page.click("[data-for='license'] button.go")
        page.wait_for_selector(".panel.bad")
        snap(page, "web-error.png", 520)
        frames += [snap(page)] * 4

        mobile = browser.new_context(
            color_scheme="dark", device_scale_factor=2, viewport={"width": 390, "height": 844}
        ).new_page()
        mobile.goto(BASE + "/?mode=search&q=example+tactical&state=YY")
        mobile.wait_for_selector(".card")
        mobile.wait_for_timeout(200)
        (OUT / "web-mobile.png").write_bytes(mobile.screenshot())
        browser.close()
    old = OUT / "demo-web.gif"
    frames[0].save(
        old,
        save_all=True,
        append_images=frames[1:],
        duration=450,
        loop=0,
        optimize=True,
    )


if __name__ == "__main__":
    main()
