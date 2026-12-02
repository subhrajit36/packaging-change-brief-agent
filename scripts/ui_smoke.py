"""Drive the real UI with Playwright and save screenshots (dev tool, not shipped).

    .venv/Scripts/python scripts/ui_smoke.py http://127.0.0.1:8000 <out_dir>
"""
from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
out = Path(sys.argv[2] if len(sys.argv) > 2 else "shots")
out.mkdir(parents=True, exist_ok=True)
errors: list[str] = []

with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={"width": 1500, "height": 920})
    pg.on("console", lambda m: m.type == "error" and errors.append(m.text))
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(base)
    pg.get_by_role("button", name="Use sample").click()
    pg.wait_for_timeout(400)
    pg.screenshot(path=str(out / "1_upload.png"))
    pg.get_by_role("button", name="Analyse").click()
    pg.wait_for_selector("text=events", timeout=20000)
    pg.wait_for_timeout(1500)
    pg.screenshot(path=str(out / "2_running.png"))
    pg.wait_for_selector("text=Done:", timeout=60000)
    pg.wait_for_timeout(1200)
    pg.screenshot(path=str(out / "3_done.png"))
    # click a row -> artwork should fly to it
    pg.locator("tr#row-R4").click()
    pg.wait_for_timeout(600)
    pg.screenshot(path=str(out / "4_row_selected.png"))
    # answer the serving-size question via a chip, submit
    pg.get_by_role("button", name="85 g (same as today)").click()
    pg.get_by_role("button", name="Submit 1 answer").click()
    pg.wait_for_timeout(3500)
    pg.screenshot(path=str(out / "5_after_answer.png"))
    pg.get_by_role("tab", name="Debug").click()
    pg.wait_for_timeout(300)
    pg.screenshot(path=str(out / "6_debug.png"))
    pg.set_viewport_size({"width": 390, "height": 844})
    pg.wait_for_timeout(500)
    pg.screenshot(path=str(out / "7_mobile.png"), full_page=False)
    pg.mouse.wheel(0, 900)
    pg.wait_for_timeout(300)
    pg.screenshot(path=str(out / "8_mobile_scrolled.png"), full_page=False)
    b.close()

print("console errors:", errors or "none")
