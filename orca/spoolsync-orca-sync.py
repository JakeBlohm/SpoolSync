"""Keep OrcaSlicer's filament list in step with SpoolSync.

Runs in the background on the PC (started at log-on by the installer). Every 30 s it asks
SpoolSync for its Orca profiles - "SpoolSync - Loaded spool" plus one per filament in stock - and
writes them into Orca's user filament folder(s). Profiles whose filament is gone are removed.
Only files named "SpoolSync - ..." are ever touched; your own Orca profiles are left alone.
Orca reads profiles when it starts, so changes show up the next time Orca opens.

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
            target.write_text(text, encoding="utf-8")
            (d / (name[:-5] + ".info")).write_text(p.get("info", ""), encoding="utf-8")
            stats["written"] += 1
        for old in d.glob(PREFIX + "*.json"):
            if old.name not in wanted:
                old.unlink(missing_ok=True)
                old.with_suffix(".info").unlink(missing_ok=True)
                stats["removed"] += 1
    return stats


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
    last = None
    failing = False
    while True:
        try:
            data = fetch(args.server, args.token)
            if data.get("version") != last:
                stats = apply(data, filament_dirs(root))
                last = data.get("version")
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
