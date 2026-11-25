"""Keep OrcaSlicer's filament list in step with SpoolSync.

Runs in the background on the PC (started at log-on by the installer). Every 30 s it asks
SpoolSync for its Orca profiles - "SpoolSync - Loaded spool" plus one per filament in stock - and
writes them into Orca's user filament folder(s). Profiles whose filament is gone are removed.
Only files named "SpoolSync - ..." are ever touched; your own Orca profiles are left alone.
Orca reads profiles when it starts, so changes show up the next time Orca opens.

Signed in to Orca's cloud: Orca downloads its cloud copy of a preset over the local file when the
cloud copy looks current. So when a "SpoolSync - ..." preset already has a cloud id, the file is
written as a local edit (sync_info = update, newer updated_time): Orca uploads ours instead of
restoring the old one. The script also checks every loop (not just when SpoolSync changes), so a
file Orca replaced is put back, and it keeps itself up to date from SpoolSync (/orca-tools/).

    pythonw spoolsync-orca-sync.py --server http://192.168.178.54:8000
    python  spoolsync-orca-sync.py --server http://192.168.178.54:8000 --once     (one sync, prints what it did)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

PREFIX = "SpoolSync - "


def orca_root() -> Path:
    if os.name == "nt":
        return Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "OrcaSlicer"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "OrcaSlicer"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "OrcaSlicer"


def filament_dirs(root: Path) -> list[Path]:
    """Orca keeps user presets per account: user/default (not signed in) and user/<id>."""
    user = root / "user"
    dirs = [d / "filament" for d in user.iterdir() if d.is_dir()] if user.is_dir() else []
    if not dirs:
        dirs = [user / "default" / "filament"]
    return dirs


def fetch(server: str, token: str | None) -> dict:
    req = urllib.request.Request(server.rstrip("/") + "/api/orca/profiles")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def read_info(path: Path) -> dict:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    out = {}
    for line in text.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def info_for(existing: dict, server_info: str) -> str:
    """Keep the cloud id Orca gave this preset and mark our file as the newer local edit."""
    if existing.get("setting_id"):
        return (f"sync_info = update\nuser_id = {existing.get('user_id', '')}\n"
                f"setting_id = {existing['setting_id']}\nbase_id = \nupdated_time = {int(time.time())}\n")
    return server_info


def apply(data: dict, dirs: list[Path]) -> dict:
    """Write/update/remove SpoolSync profiles. Returns counts."""
    wanted = {p["file"]: p for p in data.get("profiles", []) if p["file"].startswith(PREFIX)}
    stats = {"written": 0, "removed": 0, "unchanged": 0}
    for d in dirs:
        d.mkdir(parents=True, exist_ok=True)
        for name, p in wanted.items():
            target = d / name
            text = json.dumps(p["json"], indent=4)
            try:
                same = json.loads(target.read_text(encoding="utf-8")) == p["json"]
            except (OSError, ValueError):
                same = False
            if same:
                stats["unchanged"] += 1
                continue
            info_path = d / (name[:-5] + ".info")
            info = info_for(read_info(info_path), p.get("info", ""))
            target.write_text(text, encoding="utf-8")
            info_path.write_text(info, encoding="utf-8")
            stats["written"] += 1
        for old in d.glob(PREFIX + "*.json"):
            if old.name not in wanted:
                old.unlink(missing_ok=True)
                old.with_suffix(".info").unlink(missing_ok=True)
                stats["removed"] += 1
    return stats


def self_update(server: str, argv) -> None:
    """Replace this script with SpoolSync's current copy and restart it, if they differ."""
    try:
        with urllib.request.urlopen(server.rstrip("/") + "/orca-tools/spoolsync-orca-sync.py", timeout=10) as r:
            new = r.read().decode("utf-8")
        me = Path(__file__)
        if "def main(" not in new or new == me.read_text(encoding="utf-8"):
            return
        compile(new, str(me), "exec")
        me.write_text(new, encoding="utf-8")
        log("updated the sync script from SpoolSync - restarting it")
        os.execv(sys.executable, [sys.executable, str(me), *(argv if argv is not None else sys.argv[1:])])
    except Exception as e:
        log(f"self-update skipped: {e}")


def log_path() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "SpoolSync"
    base.mkdir(parents=True, exist_ok=True)
    return base / "orca-sync.log"


def log(msg: str) -> None:
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    if sys.stdout is not None:
        print(line)
    try:
        p = log_path()
        if p.exists() and p.stat().st_size > 200_000:
            p.write_text("", encoding="utf-8")
        with p.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Sync SpoolSync filaments into OrcaSlicer.")
    ap.add_argument("--server", required=True)
    ap.add_argument("--token", default=os.environ.get("SPOOLSYNC_TOKEN") or None)
    ap.add_argument("--orca-dir", default=None, help="OrcaSlicer settings folder (default: the usual place)")
    ap.add_argument("--interval", type=float, default=30)
    ap.add_argument("--once", action="store_true")
    args = ap.parse_args(argv)

    root = Path(args.orca_dir) if args.orca_dir else orca_root()
    last_self_check = 0.0
    failing = False
    while True:
        try:
            data = fetch(args.server, args.token)
            # every loop: also puts back files Orca's cloud sync replaced (cheap - ~20 small files)
            stats = apply(data, filament_dirs(root))
            if not args.once and time.time() - last_self_check > 1800:
                last_self_check = time.time()
                self_update(args.server, argv)
            if stats["written"] or stats["removed"] or args.once:
                log(f"synced {len(data.get('profiles', []))} profiles to {root}: "
                    f"{stats['written']} written, {stats['removed']} removed")
            if failing:
                log("SpoolSync reachable again")
            failing = False
        except Exception as e:  # keep running: server restarts, PC offline, ...
            if not failing or args.once:
                log(f"can't sync yet: {e}")
            failing = True
        if args.once:
            return 0 if not failing else 1
        time.sleep(args.interval)


if __name__ == "__main__":
    sys.exit(main())
