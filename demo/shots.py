#!/usr/bin/env python3
"""Capture demo screenshots of the running PhishGraph app (port 8000).

Requires Playwright Chromium (dev-only, not in requirements.txt):
    .venv/bin/pip install playwright && .venv/bin/playwright install chromium
"""

from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8000"
VIEWS = [
    ("inbox", "#inbox"),
    ("email_m101", "#email/m101"),
    ("campaigns", "#campaigns"),
    ("graph", "#graph"),
    ("cypher", "#cypher"),
]

OUT = Path(__file__).resolve().parent / "shots"
OUT.mkdir(parents=True, exist_ok=True)

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1280, "height": 860})
    for name, frag in VIEWS:
        page.goto(f"{BASE}/{frag}")
        page.wait_for_timeout(4500)  # API fetches + force layout settle
        page.screenshot(path=str(OUT / f"{name}.png"))
        print("shot:", name)
    browser.close()
print("done")
