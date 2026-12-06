#!/usr/bin/env python3
"""Capture the README screenshots and GIF from the web tool running on the synthetic demo data.

    ffl-lookup --data-dir /tmp/demo update --ffl-file examples/demo/0000-ffl-list.csv \\
        --zcta-file examples/demo/zcta.txt
    ffl-lookup --data-dir /tmp/demo serve --port 18793 &
    pip install playwright pillow && python tools/make_screenshots.py http://127.0.0.1:18793
"""

import io
import sys
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:18793"
OUT = Path(__file__).resolve().parent.parent / ".github" / "screenshots"


def snap(page, name=None, height=760):
    page.set_viewport_size({"width": 920, "height": height})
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
        page.wait_for_selector("#foot div")
        frames += [snap(page)] * 3

        page.fill("#zip", "00144")
        frames += [snap(page)] * 2
        page.click("button.go")
        page.wait_for_selector(".card")
        page.wait_for_timeout(200)
        snap(page, "web-radius.png", 900)
        frames += [snap(page)] * 5

        page.check("#transfer")
        page.select_option("#radius", "50")
        page.click("button.go")
        page.wait_for_timeout(300)
        frames += [snap(page)] * 3

        page.click("[data-mode=license]")
        page.fill("#license", "9-00-07")
        page.click("button.go")
        page.wait_for_selector(".card")
        page.wait_for_timeout(200)
        snap(page, "web-license.png", 900)
        frames += [snap(page)] * 5

        page.fill("#license", "9-1-2-3")
        page.click("button.go")
        page.wait_for_selector("#msg.err")
        snap(page, "web-error.png", 420)
        frames += [snap(page)] * 4
        browser.close()
    frames[0].save(
        OUT / "demo-web.gif",
        save_all=True,
        append_images=frames[1:],
        duration=450,
        loop=0,
        optimize=True,
    )


if __name__ == "__main__":
    main()
