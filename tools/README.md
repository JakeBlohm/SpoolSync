# Tools

| Script | What it does |
|---|---|
| `web_check.py` | `python3 tools/web_check.py check`: starts `serve.sh`, loads every page at 1280 px and 390 px (Playwright), fails on HTTP or JS console errors or missing expected text. `shots <dir>` saves screenshots. Pages and expected text: `web_pages.json` |
| `ui_flows.py` | `python3 tools/ui_flows.py`: clicks through flows a page load can't check (editing a preset doesn't duplicate it, adding creates one, spool multi-select). Run by check.sh |
| `camera_check.js` | `node tools/camera_check.js <clip.mp4> [--drop-every 60 --drop-len 3]`: plays a fake go2rtc stream (optionally with dropped frames, `--squash`ed frame durations, a fast `--clock` or `--burst` delivery; `--rtc peer|error|deaf` answers WebRTC offers too) through `camera.html` in headless Chromium and prints decoded fps / reconnects / jumps. Used by `tests/test_camera_player.py` |
| `probe_k2.py` | `python tools/probe_k2.py <printer-ip> --out <dir>`: reads the K2's Moonraker/WebSocket state into JSON + `summary.txt` |
| `cfs_watch.py` | On CT 102: `.venv/bin/python tools/cfs_watch.py` logs every CFS slot change (printer's type/colour/name/rfid, SpoolSync's spool in the slot, SpoolSync's writes) to `/root/cfswatch/log.txt` (+ raw boxsInfo in `raw.jsonl`, current state in `now.txt`). Read-only; stops after `--hours` (8) |
| `probe_timelapse.py` | Probes the K2's timelapse API |
| `export_real_api.py` | Writes real server JSON for the Android contract tests (used by check.sh and the GitHub app build) |
| `setup_android_sdk.sh` | Installs the Android SDK locally and writes `tools/android_env.sh` |
| `kt_hints.py` | `python3 tools/kt_hints.py <gradle.log>`: suggests imports for Kotlin "Unresolved reference" errors (check.sh runs it when gradle fails) |
| `make_icons.py` | Regenerates the app/site icons |
