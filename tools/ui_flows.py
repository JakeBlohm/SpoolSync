#!/usr/bin/env python3
"""Click-through checks for flows the page-load check can't see (run by check.sh).

  python3 tools/ui_flows.py

Starts the app like web_check.py (demo data), then:
- editing and saving a preset updates it and never creates a second one
- adding a preset creates exactly one
- bulk-selecting spools shows the bar with the right count
"""
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from web_check import BASE, start_server, stop_server  # noqa: E402


def api(path: str):
    return json.load(urllib.request.urlopen(BASE + path))


def main() -> int:
    from playwright.sync_api import sync_playwright

    proc = start_server()
    problems = []
    try:
        with sync_playwright() as pw:
            page = pw.chromium.launch().new_page(viewport={"width": 1280, "height": 1000})
            page.on("pageerror", lambda e: problems.append(f"JS error: {e}"))
            page.on("dialog", lambda d: d.accept())

            # presets: edit + save must not duplicate
            page.goto(BASE + "/presets.html", wait_until="networkidle")
            before = len(api("/api/presets"))
            target = api("/api/presets")[0]
            for flow in ("0.97", "0.95"):
                page.locator("#presets-tbody tr", has_text=target["name"]).first \
                    .get_by_role("button", name="Edit").click()
                page.wait_for_timeout(600)
                page.fill("#o-flow_ratio", flow)
                page.locator("#dlg-preset button[type=submit]").click()
                page.wait_for_timeout(1200)
            after = api("/api/presets")
            if len(after) != before:
                problems.append(f"editing a preset changed the preset count {before} -> {len(after)}")
            saved = next((p for p in after if p["id"] == target["id"]), {})
            if (saved.get("orca") or {}).get("flow_ratio") != 0.95:
                problems.append("editing a preset didn't save the change")

            # presets: add creates exactly one
            page.get_by_role("button", name="Add preset").click()
            page.wait_for_timeout(600)
            page.fill("#p-name", "Flow Check PLA")
            page.fill("#p-brand", "Check")
            page.fill("#p-material", "PLA")
            page.fill("#p-empty-spool", "200")
            page.locator("#dlg-preset button[type=submit]").click()
            page.wait_for_timeout(1200)
            if len(api("/api/presets")) != before + 1:
                problems.append("adding a preset didn't create exactly one")

            # spools: multi-select bar
            page.goto(BASE + "/spools.html", wait_until="networkidle")
            page.wait_for_timeout(800)
            page.locator(".sel-one").nth(0).check()
            page.locator(".sel-one").nth(1).check()
            if page.inner_text("#bulk-count") != "2 selected":
                problems.append("bulk bar doesn't show '2 selected'")
    finally:
        stop_server(proc)

    for p in problems:
        print("PROBLEM:", p)
    print("UI FLOWS PASSED" if not problems else "UI FLOWS FAILED")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
