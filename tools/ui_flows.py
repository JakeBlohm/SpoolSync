#!/usr/bin/env python3
"""Click-through checks for flows the page-load check can't see (run by check.sh).

  python3 tools/ui_flows.py

Starts the app like web_check.py (demo data), then:
- editing and saving a preset updates it and never creates a second one
- adding a preset creates exactly one
- Pull now asks about files that are gone from the PC and deletes them on OK
- bulk-selecting spools shows the bar with the right count
- Settings -> OrcaSlicer "print together" box saves and reloads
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

            # files: a gcode's own picture shows as its icon (it stayed a cube: lazy detached img)
            import base64, struct, uuid, zlib

            def _png():
                raw = b"".join(b"\x00" + bytes([220, 60, 60]) * 8 for _ in range(8))
                ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
                return (b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0))
                        + ch(b"IDAT", zlib.compress(raw)) + ch(b"IEND", b""))
            enc = base64.b64encode(_png()).decode()
            gcode = (f"; HEADER_BLOCK_START\n; HEADER_BLOCK_END\n;\n; thumbnail begin 8x8 {len(enc)}\n; {enc}\n"
                     "; thumbnail end\nG28\n").encode()
            boundary = uuid.uuid4().hex
            body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"flowthumb.gcode\"\r\n"
                    "Content-Type: application/octet-stream\r\n\r\n").encode() + gcode + f"\r\n--{boundary}--\r\n".encode()
            urllib.request.urlopen(urllib.request.Request(BASE + "/api/files/upload", data=body, method="POST",
                                   headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}))
            page.goto(BASE + "/files.html", wait_until="networkidle")
            page.wait_for_timeout(1500)
            row = page.locator("tr", has_text="flowthumb.gcode").first
            bg = row.locator(".file-thumb").evaluate("e => e.style.backgroundImage") if row.count() else ""
            if "thumb" not in bg:
                problems.append(f"a gcode's picture isn't shown as its file icon (background: {bg!r})")
            else:
                row.locator(".file-thumb").click()
                page.wait_for_timeout(300)
                if not page.locator("#dlg-thumb[open] #thumb-big").count():
                    problems.append("clicking a file's picture doesn't open it enlarged")
                page.locator("#thumb-close").click()

            # files: Print shows the file's colours next to the CFS slots that have them loaded
            multi = ("; filament used [g] = 10.00, 5.00\n; filament_type = PLA;PLA\n"
                     "; filament_colour = #FFFFFF;#000000\n"
                     "; filament_settings_id = \"SS - White PLA · Flow\";\"SS - Black PLA · Flow\"\nG28\n").encode()
            body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"flowmulti.gcode\"\r\n"
                    "Content-Type: application/octet-stream\r\n\r\n").encode() + multi + f"\r\n--{boundary}--\r\n".encode()
            urllib.request.urlopen(urllib.request.Request(BASE + "/api/files/upload", data=body, method="POST",
                                   headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}))
            page.goto(BASE + "/files.html", wait_until="networkidle")
            page.wait_for_timeout(800)
            page.locator("tr", has_text="flowmulti.gcode").first.get_by_role("button", name="Print").click()
            page.wait_for_timeout(1200)
            rows = page.locator("#print-spools .ps-file").count()
            if rows != 2 or page.locator("#print-spools select").count() != 2:
                problems.append(f"the Print dialog doesn't list the file's 2 colours against the CFS ({rows})")
            page.locator("#print-cancel").click()
            # files: hovering a colour dot shows its quick name; clicking the dots lists the full names
            tip = page.locator("tr", has_text="flowmulti.gcode").first.locator(".f-dot").last.get_attribute("title") or ""
            if tip != "Black\nPLA":
                problems.append(f"a colour dot's hover text isn't the quick name ({tip!r})")
            page.locator("tr", has_text="flowmulti.gcode").first.locator(".f-dots").click()
            page.wait_for_timeout(1200)
            names = page.locator("#colours-list .colour-row .type-main").all_inner_texts()
            if names != ["SS - White PLA · Flow", "SS - Black PLA · Flow"]:
                problems.append(f"the colour dots don't list the sliced filament names ({names})")
            page.locator("#colours-close").click()

            # files: Pull now asks about files gone from the PC, and "OK" deletes them here
            page.click("#btn-pull")
            page.wait_for_timeout(500)
            urllib.request.urlopen(urllib.request.Request(
                BASE + "/api/files/pull/done", method="POST", headers={"Content-Type": "application/json"},
                data=json.dumps({"request": api("/api/files/pull")["request"], "removed": 1,
                                 "gone": ["flowmulti.gcode"]}).encode()))
            page.wait_for_timeout(3000)
            if any(f["name"] == "flowmulti.gcode" for f in api("/api/files")["files"]):
                problems.append("Pull now: a file gone from the PC isn't deleted after OK")

            # presets: edit + save must not duplicate
            page.goto(BASE + "/presets.html", wait_until="networkidle")
            before = len(api("/api/presets"))
            target = api("/api/presets")[0]
            for flow in ("0.97", "0.95"):
                page.locator("#presets-tbody tr", has_text=target["name"]).first \
                    .get_by_role("button", name="Edit").click()
                page.wait_for_timeout(600)
                page.fill("#o-flow_ratio", flow)
                page.fill("#p-dry-hours", "9")
                page.locator("#dlg-preset button[type=submit]").click()
                page.wait_for_timeout(1200)
            after = api("/api/presets")
            if len(after) != before:
                problems.append(f"editing a preset changed the preset count {before} -> {len(after)}")
            saved = next((p for p in after if p["id"] == target["id"]), {})
            if (saved.get("orca") or {}).get("flow_ratio") != 0.95:
                problems.append("editing a preset didn't save the change")
            if saved.get("dry_hours") != 9:
                problems.append("hours to dry didn't save")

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

            # presets: import asks before overwriting, never duplicates
            import tempfile
            page.goto(BASE + "/presets.html", wait_until="networkidle")
            page.wait_for_timeout(600)
            count = len(api("/api/presets"))
            items = api("/api/presets/export")[:2]
            items[0]["nozzle_temp"] = 199
            items[1]["name"] = "Brand New From File"
            path = Path(tempfile.mkdtemp()) / "presets.json"
            path.write_text(json.dumps(items))
            page.set_input_files("#import-file", str(path))
            page.wait_for_timeout(1000)
            if not page.is_visible("#dlg-overrides"):
                problems.append("importing a changed preset didn't ask before overwriting")
            else:
                page.click("#ov-none")
                page.wait_for_timeout(1200)
                now = api("/api/presets")
                if len(now) != count + 1 or any(p["nozzle_temp"] == 199 for p in now):
                    problems.append("import with None should add only the new preset")
                page.set_input_files("#import-file", str(path))
                page.wait_for_timeout(1000)
                page.click("#ov-all")
                page.wait_for_timeout(1200)
                now = api("/api/presets")
                if len(now) != count + 1 or not any(p["nozzle_temp"] == 199 for p in now):
                    problems.append("import with Overwrite all should update, not duplicate")

            # spools: multi-select bar
            page.goto(BASE + "/spools.html", wait_until="networkidle")
            page.wait_for_timeout(800)
            page.locator(".sel-one").nth(0).check()
            page.locator(".sel-one").nth(1).check()
            if page.inner_text("#bulk-count") != "2 selected":
                problems.append("bulk bar doesn't show '2 selected'")
            # spools: add a two-tone spool via "Not listed"
            page.goto(BASE + "/spools.html", wait_until="networkidle")
            page.wait_for_timeout(600)
            page.click("#btn-add-spool")
            page.wait_for_timeout(1200)
            page.locator("#add-colours .cc-add").click()
            page.locator("#add-colours .cc-custom input[type=text]").fill("Flow Duo")
            page.locator("#add-colours .cc-custom select").first.select_option("dual")
            page.wait_for_timeout(200)
            page.locator("#add-colours .cc-extra input[type=color]").first.fill("#00ff00")
            page.click("#add-submit")
            page.wait_for_timeout(1500)
            duo = [s for s in api("/api/spools") if s["colour_name"] == "Flow Duo"]
            if not duo or duo[0]["colour_style"] != "dual" or len(duo[0]["colours"]) != 2 or duo[0]["colours"][1] != "#00FF00":
                problems.append(f"adding a two-tone spool didn't save both colours: {duo[:1]}")

            # CFS: the Storage page has a CFS area; Remove then Set a slot's spool, and it sticks
            page.goto(BASE + "/storage.html", wait_until="networkidle")
            page.wait_for_timeout(800)
            cfs = page.locator("section.card", has_text="CFS").first
            if not cfs.is_visible():
                problems.append("Storage page has no CFS area")
            else:
                before = next(x for x in api("/api/slots") if 1 <= x["slot_no"] <= 16 and x["spool"])
                n = [x["slot_no"] for x in api("/api/slots") if 1 <= x["slot_no"] <= 16].index(before["slot_no"])
                # the CFS tiles look like the other storage tiles: click one for Set / Remove
                cfs.locator(".slot-tile").nth(n).click()
                page.locator("#cfs-remove").click()
                page.wait_for_timeout(1000)
                if page.locator("section.card", has_text="CFS").first.locator(".slot-tile select").count():
                    problems.append("CFS tiles still have their own pickers instead of looking like storage tiles")
                page.locator("section.card", has_text="CFS").first.locator(".slot-tile").nth(n).click()
                page.locator("#cfs-select").select_option(str(before["spool"]["id"]))
                page.locator("#cfs-set").click()
                page.wait_for_timeout(1000)
                after = next(x for x in api("/api/slots") if x["slot_no"] == before["slot_no"])
                if not after["spool"] or after["spool"]["id"] != before["spool"]["id"]:
                    problems.append("setting a CFS slot's spool on the Storage page didn't save")

                # drag: the CFS spool onto Unplaced, then back onto its CFS slot
                def drag_to(src, dst):
                    a, b = src.bounding_box(), dst.bounding_box()
                    page.mouse.move(a["x"] + 20, a["y"] + 12)
                    page.mouse.down()
                    page.mouse.move(a["x"] + 60, a["y"] + 40, steps=4)
                    page.mouse.move(b["x"] + 30, b["y"] + 20, steps=8)
                    page.mouse.up()
                    page.wait_for_timeout(1000)

                sid = before["spool"]["id"]
                cfs_tiles = lambda: page.locator("section.card", has_text="CFS").first.locator(".slot-tile")
                drag_to(cfs_tiles().nth(n), page.locator("section.card", has_text="Unplaced").first.locator("h2"))
                moved = next(x for x in api("/api/slots") if x["slot_no"] == before["slot_no"])
                if moved["spool"]:
                    problems.append("dragging a CFS spool to Unplaced didn't take it out of the slot")
                row = page.locator("section.card", has_text="Unplaced").first.locator(".spool-drag",
                                                                                     has_text=before["spool"].get("colour_name") or "")
                drag_to(row.first, cfs_tiles().nth(n))
                back = next(x for x in api("/api/slots") if x["slot_no"] == before["slot_no"])
                if not back["spool"] or back["spool"]["id"] != sid:
                    problems.append("dragging a spool onto a CFS slot didn't put it there")

                # one place per spool: drag a stored spool onto a taken CFS slot -> they swap;
                # the tile dialog's Location list offers the CFS, and Move into it swaps back
                import time as _time
                req = lambda path, body: json.load(urllib.request.urlopen(urllib.request.Request(
                    BASE + path, data=json.dumps(body).encode(), method="POST",
                    headers={"Content-Type": "application/json"})))
                gname = "Flow box %d" % _time.time()
                group = req("/api/storage/groups", {"name": gname, "slots": 2, "protection": "container"})
                other = next(x for x in api("/api/spools") if x["place"]["kind"] in ("none", "printer")
                             and not x["archived"])
                req("/api/spools/%d/move" % other["id"], {"slot_id": group["slots"][0]["id"]})
                page.reload(wait_until="networkidle")
                page.wait_for_timeout(800)
                box_tile = page.locator("section.card", has_text=gname).first.locator(".slot-tile").first
                drag_to(box_tile, cfs_tiles().nth(n))
                in_cfs = next(x for x in api("/api/slots") if x["slot_no"] == before["slot_no"])
                stored = [s for g in api("/api/storage")["groups"] if g["name"] == gname for s in g["slots"]][0]
                if not in_cfs["spool"] or in_cfs["spool"]["id"] != other["id"]:
                    problems.append("dragging a stored spool onto a taken CFS slot didn't put it there")
                if not stored["spool"] or stored["spool"]["id"] != sid:
                    problems.append("dragging onto a taken CFS slot didn't swap the old spool into storage "
                                    f"(storage now {stored['spool'] and stored['spool']['id']})")
                page.locator("section.card", has_text=gname).first.locator(".slot-tile").first.click()
                loc = page.locator("#move-place select").first
                if not any(o.startswith("CFS") for o in loc.locator("option").all_inner_texts()):
                    problems.append("the Location list in the move dialog has no CFS")
                else:
                    loc.select_option("cfs")
                    page.locator("#move-place select").nth(1).select_option("c:%d" % before["slot_no"])
                    page.locator("#tile-form button[type=submit]").first.click()
                    page.wait_for_timeout(1000)
                    back = next(x for x in api("/api/slots") if x["slot_no"] == before["slot_no"])
                    if not back["spool"] or back["spool"]["id"] != sid:
                        problems.append("Move to a CFS slot didn't put the spool there")
                    places = {x["id"]: x["place"]["kind"] for x in api("/api/spools")}
                    if places.get(other["id"]) != "storage":
                        problems.append("Move to a taken CFS slot didn't swap the other spool into storage")

            # 3D preview, live: tap a part in 3D, Skip -> confirm sends the printer's name (demo file's Peg)
            size = len(urllib.request.urlopen(BASE + "/api/files/download?path=demo_two_colour_box.gcode").read())
            job = {"name": "demo_two_colour_box", "path": "demo_two_colour_box.gcode", "progress": 0.6,
                   "file_position": int(size * 0.6), "file_size": size, "print_duration": 60, "time_left": 60}
            sent = []

            def _objects(route):
                route.fulfill(json={"supported": True, "state": "printing", "reason": "", "current": None, "objects": [
                    {"name": "BOX_ID_0_COPY_0", "excluded": False, "current": True},
                    {"name": "PEG_ID_1_COPY_0", "excluded": "PEG_ID_1_COPY_0" in sent, "current": False}]})

            def _exclude(route):
                sent.append(json.loads(route.request.post_data)["name"])
                route.fulfill(json={"ok": True, "already": False})

            page.route("**/api/printer", lambda r: r.fulfill(json={"connected": True, "state": "printing", "job": job}))
            page.route("**/api/print/objects", _objects)
            page.route("**/api/print/exclude", _exclude)
            page.goto(BASE + "/preview.html?live=1", wait_until="networkidle")
            page.wait_for_timeout(1200)
            hit = page.evaluate("""() => { for (let y = 100; y < innerHeight - 160; y += 8) for (let x = 0; x < innerWidth; x += 8)
                if (window.__gcodeView.pick(x, y) === 2) return [x, y]; return null; }""")
            if not hit:
                problems.append("3D preview: couldn't tap the Peg part in the 3D view")
            else:
                page.mouse.click(hit[0], hit[1])
                page.wait_for_timeout(300)
                sel = page.locator(".gv-part.sel")
                if sel.count() != 1 or "Peg" not in sel.inner_text():
                    problems.append("3D preview: tapping a part didn't select it in the Parts panel")
                else:
                    sel.get_by_role("button", name="Skip").click()
                    page.locator("#gv-skip-go").click()
                    page.wait_for_timeout(600)
                    if sent != ["PEG_ID_1_COPY_0"]:
                        problems.append(f"3D preview: Skip part sent {sent!r}")
                    elif page.locator(".gv-part.skipped", has_text="Peg").count() != 1:
                        problems.append("3D preview: a skipped part isn't shown as skipped")
            page.unroute("**/api/printer")

            # settings: the Orca "print together" box saves straight away and survives a reload
            page.goto(BASE + "/settings.html", wait_until="networkidle")
            box = page.locator("#orca-mix-temps")
            if not box.is_checked():
                problems.append("Settings: 'Let any SpoolSync filaments print together' isn't on by default")
            box.uncheck()
            page.wait_for_timeout(500)
            if api("/api/settings").get("orca", {}).get("mix_temps") is not False:
                problems.append("Settings: unticking the Orca print-together box didn't save")
            page.reload(wait_until="networkidle")
            page.wait_for_timeout(300)
            if page.locator("#orca-mix-temps").is_checked():
                problems.append("Settings: the Orca print-together box comes back ticked after a reload")
            page.locator("#orca-mix-temps").check()
            page.wait_for_timeout(500)
            if api("/api/settings").get("orca", {}).get("mix_temps") is not True:
                problems.append("Settings: ticking the Orca print-together box again didn't save")

            # settings: currency + default cost per kg save, and History prices prints with them
            page.goto(BASE + "/settings.html", wait_until="networkidle")
            page.fill("#currency-input", "€")
            page.fill("#default-cost-input", "18.5")
            page.click("#save-btn")
            page.wait_for_timeout(600)
            sp = api("/api/settings").get("spools", {})
            if sp.get("currency") != "€" or float(sp.get("default_cost_per_kg") or 0) != 18.5:
                problems.append(f"Settings: currency / default cost per kg didn't save ({sp!r})")
            if sp.get("low_threshold_g") is None:
                problems.append("Settings: saving the cost fields lost the low threshold")
            page.goto(BASE + "/history.html", wait_until="networkidle")
            page.wait_for_timeout(500)
            if page.locator("#spend-card").count() != 1:
                problems.append("History: no Spending card")
            elif api("/api/costs/monthly")["months"] and "€" not in page.locator("#spend-body").inner_text():
                problems.append("History: Spending card doesn't show the cost in the chosen currency")
            # phone app: with window.SpoolSyncApp (the Android WebView bridge) the Spools page offers NFC
            ctx2 = page.context.browser.new_context(viewport={"width": 400, "height": 900})
            app_page = ctx2.new_page()
            app_page.on("pageerror", lambda e: problems.append(f"JS error (app): {e}"))
            app_page.add_init_script("""
                window.__calls = [];
                window.SpoolSyncApp = { hasNfc: () => true, writeTag: (id) => window.__calls.push(['write', id]),
                  scanTag: () => window.__calls.push(['scan']), openSettings: () => window.__calls.push(['settings']),
                  version: () => 'test' };
            """)
            app_page.goto(BASE + "/spools.html", wait_until="networkidle")
            app_page.wait_for_timeout(500)
            if app_page.locator(".nav a.nav-app", has_text="Scan tag").count() != 1:
                problems.append("Phone app: no 'Scan tag' in the nav")
            else:
                app_page.locator(".nav a.nav-app", has_text="Scan tag").click()
            row_btn = app_page.locator("#spools-tbody button", has_text="tag").first
            if row_btn.count() == 0:
                problems.append("Phone app: spool rows have no tag button")
            else:
                row_btn.click()
            calls = app_page.evaluate("window.__calls")
            if not calls or calls[0] != ["scan"] or len(calls) < 2 or calls[1][0] != "write" or not calls[1][1]:
                problems.append(f"Phone app: nav/row didn't call the bridge ({calls!r})")
            app_page.locator("#spools-tbody button", has_text="Edit").first.click()
            app_page.wait_for_timeout(300)
            if not app_page.locator("#edit-write-tag").is_visible():
                problems.append("Phone app: spool dialog has no 'Write NFC tags' button")
            app_page.evaluate("window.dispatchEvent(new CustomEvent('spoolsync-tag-written', {detail: {spoolId: 1}}))")
            app_page.wait_for_timeout(300)
            if app_page.locator("#dlg-edit[open]").count():
                problems.append("Phone app: spool dialog stays open after the tags were written")
            ctx2.close()
            page.goto(BASE + "/spools.html", wait_until="networkidle")
            if page.locator(".nav a.nav-app").count() or page.locator("#spools-tbody button", has_text="Write tag").count():
                problems.append("Browser (not the app) shows phone-app NFC buttons")

            # settings: phone notification switches save straight away; the test button queues one
            page.goto(BASE + "/settings.html", wait_until="networkidle")
            page.wait_for_timeout(300)
            before = api("/api/notifications?after=-1")
            page.locator("#notify-print_done").uncheck()
            page.wait_for_timeout(500)
            if api("/api/settings").get("notify", {}).get("print_done") is not False:
                problems.append("Settings: unticking 'Print finished' notifications didn't save")
            page.locator("#notify-print_done").check()
            page.wait_for_timeout(500)
            if api("/api/settings").get("notify", {}).get("print_done") is not True:
                problems.append("Settings: ticking 'Print finished' notifications again didn't save")
            page.click("#notify-test")
            page.wait_for_timeout(500)
            got = api(f"/api/notifications?after={before['last_id']}&boot={before['boot']}")
            if [i["kind"] for i in got.get("items", [])] != ["test"]:
                problems.append(f"Settings: 'Send a test notification' queued {got!r}")

            # put the repo's config.yaml back (the flow server saves into it)
            page.goto(BASE + "/settings.html", wait_until="networkidle")
            page.fill("#currency-input", "£")
            page.fill("#default-cost-input", "")
            page.click("#save-btn")
            page.wait_for_timeout(600)
    finally:
        stop_server(proc)

    for p in problems:
        print("PROBLEM:", p)
    print("UI FLOWS PASSED" if not problems else "UI FLOWS FAILED")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
