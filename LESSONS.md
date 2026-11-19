# Lessons learned

Curated by the manager. Read before every task.

- When a step's instructions and SPEC.md disagree, SPEC.md wins. Copy dicts, SQL and table rows from SPEC verbatim; never trim them to a "minimal" version (m3 shipped a 1-key config DEFAULTS instead of SPEC 3's 7 keys).
- A test that compares code to another value in the same code (e.g. `load_config(missing) == DEFAULTS`) proves nothing about SPEC. Also assert literal SPEC values (`DEFAULTS['printer']['port'] == 0`).
- Every spoolsync/*.py starts with `from __future__ import annotations`; times use `datetime.now().isoformat(timespec="seconds")`.
- Never hard-code Moonraker ports (7125/4408), box field names or CFS keys outside the one file SPEC 11 allows - check.sh greps for them.
- Use the `conn` fixture from tests/conftest.py for DB tests; never open data/spoolsync.db in tests.
- When SPEC says "first match wins" over a numbered list of patterns, loop the patterns in that order and `break` on the first hit (m5 first sorted all hits by file position - wrong).
- tools/probe_k2.py is the Phase 0 probe (SPEC 8); don't move or rename it.
- A `sqlite3.Row` never equals a tuple: compare `tuple(row) == (...)` or `row["col"] == x` (m8 lost a try on `row == (0, "complete")`).
- Tests must never open network sockets: test MoonrakerAdapter with `httpx.MockTransport` or by testing its parse helpers on dicts, and test the app with FastAPI `TestClient` and the `client` fixture.
- The browser check reads `expect` in .agent/screenshot_plan.json: each page must SHOW those exact texts after its JS runs. Render SPEC 7 wording literally (slot card: meta "Slot 1A" + bold spool label, not "Slot 1" + "1A").
- The DB schema lives only in spoolsync/db.py. Never CREATE TABLE, read sqlite_master/PRAGMA table_info, or guess column names elsewhere - query the SPEC 4 columns directly (m11 api.py did all three).
- JS must read the exact field names the API returns - open spoolsync/inventory.py `_spool_dict` / the presets SQL first. Spools have `initial_g`, `percent`, `low`; presets have `net_weight_g`. Never invent fallbacks like `total_g`/`net_g` (m13 showed "?" in every % cell).
- Form inputs go inside a `<form>` with each `<label>` above its input, or the `form input {width:100%}` CSS never applies (m14 settings labels sat next to the wrong inputs).
- Never write "fallback key list" helpers (`firstKey(obj, ["net_g","net_weight_g",...])`, `valueFor`). They hide wrong names: m13 presets.js guessed `empty_spool_g` and the Empty spool g column shipped blank. Use the one exact key from SPEC / the API (`spool_weight_g`).
- Show the number the API computed (`spool.percent`); never recompute it in JS from other fields (the dashboard divided by `initial_g` and drifted from the server).
- style.css must start with `*, *::before, *::after { box-sizing: border-box; }` - without it `width:100%` + padding makes inputs stick out of their cards at 390px.
- Never edit `.agent/screenshot_plan.json`, check.sh, SPEC.md or milestones.json - they are manager-owned and your edits are reverted (m21 wasted a whole step on it). If the page needs a new `expect` text, just render it; the manager adds the expect.
- Android (`/android`): copy the Gradle files from SPEC 14.4 verbatim, never change versions and never touch `android/gradlew` or `android/gradle/wrapper/`. Classes with unit tests must not import `android.*` or `org.json` (both are stubs on the JVM) - keep NFC/UI code thin and the logic in pure Kotlin.
- Every new public function (Python `def`, pure-Kotlin `fun`) must be called by a test in the same milestone: tests/test_*.py, or android/app/src/test/**/*Test.kt for Kotlin. Otherwise an extra test-writing round runs (m15, m20, m22).
- When a milestone says "per SPEC X" for a file, open that SPEC bullet and implement EVERY function it lists with SPEC's exact names and signatures (m29 skipped ApiClient `spool(id)`/`presets()` and invented an 8-arg createSpool instead of `createSpool(NewSpool)`).
- Kotlin models: a non-null field without a default must exist in the server's JSON or decoding throws. Decode `real_api/*.json` (real server output, written by check.sh) in tests, never only hand-written JSON (Preset.colour_name isn't in /api/presets).
- Kotlin compile error `Unresolved reference: X`: never guess another package - check.sh prints `KT HINT: X -> import a.b.X` (or "member of ...Scope: no import, call it inside that lambda"); apply it exactly (m32 lost a whole try on ExposedDropdownMenu/menuAnchor/Alignment imports). `python3 tools/kt_hints.py <file-with-errors>` works standalone too.
- Test fixtures for an external API (Moonraker, printer) copy the REAL response envelope from SPEC/printer/moonraker.py: `{"result": {"status": {...}}}`, files list under `result`. A fixture in the wrong shape lets broken code pass (m41: probe read `result.objects`).
- Style links that act as buttons with the shared `.btn` class only; never add per-page inline button styles.
- Spool location has ONE owner: spoolsync/storage.py (`place_of`, slot assign/swap). Load-on-printer, moisture and the UI (m46-m48) must call those functions - never write storage_slots/home_slot SQL in api.py, watcher.py or usage.py.
- If a test YOU wrote fails the same way after a code fix, suspect the test setup before editing the code again: check what the fixture already creates. The API `client` fixture's fake adapter HAS a 4-slot CFS (slots 1-4 present), so a "no CFS" test must clear slots 1-4 itself (m46 lost all 3 tries re-editing correct code). If you can't tell why, set status "blocked" and say what you need.
- One malformed SEARCH/REPLACE block (missing `=======`) makes Aider reject the WHOLE reply - nothing is applied. Keep replies to a few small blocks, and check each has `<<<<<<< SEARCH` / `=======` / `>>>>>>> REPLACE` (m48 lost 3 tries with zero edits landing).
- When a task says "edit EVERY page/file", list the files it means and make one SEARCH/REPLACE block per file. If a file is not in your chat, ask for it by full path (e.g. site/index.html) - never skip it and report done.
- A small helper used by more than one page (badges, colour swatches, `isLow`, labels) lives ONCE on `window.SS` in site/js/api.js. Before writing `function x()` in a page script, `grep -n "function x" site/js/*.js`; if it exists, move it to api.js and call `SS.x` (m481 re-wrote moistureBadge with different classes - Storage badges rendered unstyled).
