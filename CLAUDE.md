# SpoolSync

Filament tracker for Jake's Creality K2 (stock firmware, no root) + CFS. Coded by Claude in chat
(the overnight coder built v1–v4; it no longer touches this repo). One branch: `main`.

## Layout
| Path | What |
|---|---|
| `spoolsync/` | FastAPI server (Moonraker + Creality WebSocket adapters, SQLite with migrations, Orca proxy, updater) |
| `site/` | Web UI (plain HTML/CSS/JS, no build step), the main UI |
| `android/` | Kotlin app: the web UI in a WebView plus native NFC tag read/write (`window.SpoolSyncApp` bridge) |
| `orca/` | OrcaSlicer PC helper, installer and export check |
| `tests/` | pytest (`tests/fixtures/real/` = captured from the real K2) |
| `tools/` | Helpers, see `tools/README.md` |
| `SPEC.md` | Design spec by section; later sections beat earlier ones |

## Working rules
- Run `python3 -m pytest -q` before every push. `./check.sh` is the full check (pytest, the greps below, Android build if the SDK is set up, browser page check, click-through flows in `tools/ui_flows.py` - add a flow there when changing a save/submit path).
- Push finished, tested work straight to `main`; no need to ask. Jake deploys with the update button on the server (SpoolSync → Settings → Updates).
- Moonraker ports appear only in `spoolsync/config.py` / `printer/moonraker.py`; box field names only in `spoolsync/box.py`; CFS AES keys only in `spoolsync/tagcodec.py` (check.sh greps for these).
- Invented test fixtures carry the marker `INVENTED FIXTURE - replace with real data`. Real captures go in `tests/fixtures/real/`.
- Never invent CFS material codes. Use the real Creality list in `spoolsync/cfs_codes.py`.
- The Orca proxy streams uploads and never buffers them.
- The Android app is built by GitHub Actions on pushes to `main` that touch `android/**` (release `app-latest`). Cloud sessions can't reach Google/Gradle, so don't build it locally there.
- Deployment, K2 facts and open items are kept in repo `JakeBlohm/BranchLabData` (`claude/spoolsync*.md`, synced into Jake's "Home Server (BranchLab)" project). Update them there when something changes; hand-overs between Jake's two Claude accounts go in its `claude/notes-between-claudes.md`.
