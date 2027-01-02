r"""Keep OrcaSlicer's filament list in step with SpoolSync.

Runs in the background on the PC (started at log-on by the installer). Every 30 s it asks
SpoolSync for its Orca profiles - "SS - Loaded spool" plus one per filament in stock - and
writes them into Orca's user filament folder(s). Profiles whose filament is gone are removed.
Only files named "SS - ..." (or the old "SpoolSync - ...") are ever touched; your own Orca profiles are left alone.
Orca reads profiles when it starts, so changes show up the next time Orca opens.

Signed in to Orca's cloud: Orca downloads its cloud copy of a preset over the local file when the
cloud copy looks current. So when an "SS - ..." preset already has a cloud id, the file is
written as a local edit (sync_info = update, newer updated_time): Orca uploads ours instead of
restoring the old one. The script also checks every loop (not just when SpoolSync changes), so a
file Orca replaced is put back, and it keeps itself up to date from SpoolSync (/orca-tools/).

Gcode folder (optional): set "gcode_folder" in %LOCALAPPDATA%\SpoolSync\settings.json (the
installer does this from $env:SPOOLSYNC_GCODE_DIR). New or changed .gcode/.bgcode files in it are
uploaded to the printer (through SpoolSync) into the same subfolders. A file moved, renamed or
deleted in that folder is moved or deleted there too. Only files this PC sent (or found already
there, identical) are ever removed: files that only exist on the printer/SpoolSync are left alone.
Files already on the printer with the same size are not re-sent.

    pythonw spoolsync-orca-sync.py --server http://192.168.178.54:8000
    python  spoolsync-orca-sync.py --server http://192.168.178.54:8000 --once     (one sync, prints what it did)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

PREFIX = "SS - "
OLD_PREFIXES = ("SpoolSync - ",)  # SpoolSync profiles under their earlier names: removed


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
    prefix = data.get("prefix") or PREFIX
    ours = tuple({prefix, PREFIX, *OLD_PREFIXES, *(data.get("old_prefixes") or [])})
    wanted = {p["file"]: p for p in data.get("profiles", []) if p["file"].startswith(prefix)}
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
        for old in d.glob("*.json"):
            if old.name.startswith(ours) and old.name not in wanted:
                old.unlink(missing_ok=True)
                old.with_suffix(".info").unlink(missing_ok=True)
                stats["removed"] += 1
    return stats


GCODE_EXT = (".gcode", ".bgcode", ".gco", ".g")


def settings_path() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "SpoolSync" / "settings.json"


def load_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))  # PowerShell 5 writes a BOM
    except (OSError, ValueError):
        return {}


def _get_json(server: str, token: str | None, path: str) -> dict:
    req = urllib.request.Request(server.rstrip("/") + path)
    if token:
        req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read())


def upload_gcode(server: str, token: str | None, folder: str, file: Path) -> None:
    """POST one file to SpoolSync's /api/files/upload (multipart, stdlib only)."""
    import uuid

    boundary = "----spoolsync" + uuid.uuid4().hex
    name = file.name.replace('"', "")
    body = b"".join([
        f'--{boundary}\r\nContent-Disposition: form-data; name="path"\r\n\r\n{folder}\r\n'.encode(),
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
        f"Content-Type: application/octet-stream\r\n\r\n".encode(),
        file.read_bytes(),
        f"\r\n--{boundary}--\r\n".encode(),
    ])
    req = urllib.request.Request(server.rstrip("/") + "/api/files/upload", data=body, method="POST")
    req.add_header("Content-Type", "multipart/form-data; boundary=" + boundary)
    if token:
        req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=600) as r:
        r.read()


def delete_remote(server: str, token: str | None, path: str, is_dir: bool = False) -> None:
    req = urllib.request.Request(server.rstrip("/") + "/api/files?path=" + urllib.parse.quote(path)
                                 + ("&dir=1" if is_dir else ""), method="DELETE")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=60) as r:
        r.read()


# extra keys in the state file; file keys are relative paths, so they never start with "/"
ROOT_KEY = "/root"   # the PC folder the state belongs to
HELD_KEY = "/held"   # gone from the PC, but not deleted on the printer until Jake says so
MASS_DELETE = 5      # more files than this AND more than are left = probably not on purpose


class GcodeSync:
    """Mirror gcode from a PC folder to the printer, keeping subfolders: new/changed files are
    uploaded, files that were moved or deleted on the PC are removed (see remove_gone)."""

    def __init__(self, server: str, token: str | None, state_file: Path, uploader=None, lister=None,
                 browser=None, deleter=None):
        self.server, self.token = server, token
        self.state_file = state_file
        self.state = load_json(state_file)          # relpath -> [size, mtime_ns] already on the printer
        self.missing: set = set()                   # relpaths gone from the PC last loop
        # the whole listing of a printer folder, and delete (path, is_dir)
        self.browse = browser or (lambda folder: _get_json(server, token, "/api/files?path=" + urllib.parse.quote(folder)))
        self.delete = deleter or (lambda path, is_dir: delete_remote(server, token, path, is_dir))
        self.seen: dict = {}                        # relpath -> (size, mtime_ns) last loop (still being written?)
        self.upload = uploader or (lambda folder, f: upload_gcode(server, token, folder, f))
        self.list_remote = lister or (lambda folder: {
            f["name"]: {"size": f.get("size"), "modified": f.get("modified")}
            for f in _get_json(server, token, "/api/files?path=" + urllib.parse.quote(folder)).get("files", [])})

    def run(self, root: Path, now_please: bool = False) -> dict:
        """now_please (Pull now from SpoolSync): don't wait a loop to see the file is finished,
        only that it hasn't changed for 3 s."""
        stats = {"uploaded": 0, "already_there": 0, "removed": 0, "failed": 0, "errors": [], "gone": []}
        if not root.is_dir():
            return stats
        before = json.dumps(self.state)
        first_look = ROOT_KEY not in self.state
        if self.state.get(ROOT_KEY, str(root)) != str(root):
            # another folder was set: what the old one had says nothing about this one
            self.state, self.missing, first_look = {}, set(), False
        remote_cache: dict = {}
        now = time.time()
        files, complete = self.scan(root)
        if complete or not first_look:  # the first look only counts when it saw everything
            self.state[ROOT_KEY] = str(root)
        for f, st in files:
            rel = f.relative_to(root).as_posix()
            sig = [st.st_size, st.st_mtime_ns]
            folder = f.parent.relative_to(root).as_posix()
            folder = "" if folder == "." else folder
            if self.state.get(rel) == sig:
                # sent before. On Pull now, send it again if it's gone from the printer (e.g. a
                # duplicate was cleaned up on the K2's screen)
                if not now_please:
                    continue
                if folder not in remote_cache:
                    try:
                        remote_cache[folder] = self.list_remote(folder)
                    except Exception:
                        remote_cache[folder] = None
                if remote_cache[folder] is None or f.name in remote_cache[folder]:
                    continue
                self.state.pop(rel, None)
            # wait until the file has stopped changing (slicer still writing it)
            if now_please:
                if now - st.st_mtime < 3:
                    continue
            elif self.seen.get(rel) != tuple(sig) or now - st.st_mtime < 5:
                self.seen[rel] = tuple(sig)
                continue
            try:
                if rel not in self.state:  # never sent by us: maybe it's on the printer already
                    if folder not in remote_cache:
                        try:
                            remote_cache[folder] = self.list_remote(folder)
                        except Exception:
                            remote_cache[folder] = None
                    there = (remote_cache[folder] or {}).get(f.name)
                    if not isinstance(there, dict):
                        there = {"size": there, "modified": None}
                    # same size AND not older than this file: it's this one (a re-slice of the
                    # same size but newer must still go up)
                    if there.get("size") == st.st_size and (there.get("modified") is None
                                                            or there["modified"] >= st.st_mtime - 2):
                        self.state[rel] = sig
                        stats["already_there"] += 1
                        continue
                self.upload(folder, f)
                self.state[rel] = sig
                stats["uploaded"] += 1
                log(f"uploaded {rel} to the printer")
            except Exception as e:
                stats["failed"] += 1
                stats["errors"].append(f"{rel}: {e}"[:300])
                log(f"upload of {rel} failed, will retry: {e}")
        if complete:  # a folder that couldn't be read would look like deleted files
            here = {f.relative_to(root).as_posix(): [st.st_size, st.st_mtime_ns] for f, st in files}
            self.remove_gone(root, here, stats, now_please, first_look)
        if json.dumps(self.state) != before:
            try:
                self.state_file.write_text(json.dumps(self.state), encoding="utf-8")
            except OSError:
                pass
        return stats

    @staticmethod
    def scan(root: Path) -> tuple[list, bool]:
        """([(file, stat)], everything could be read?)"""
        errors: list = []
        found = []
        for folder, _dirs, names in os.walk(root, onerror=errors.append):
            for n in names:
                f = Path(folder) / n
                if f.suffix.lower() not in GCODE_EXT or n.startswith((".", "~")):
                    continue
                try:
                    if f.is_file():
                        found.append((f, f.stat()))
                except OSError as e:
                    errors.append(e)
        return sorted(found, key=lambda x: x[0]), not errors

    def remove_gone(self, root: Path, here: dict, stats: dict, now_please: bool, first_look: bool) -> None:
        """Delete on the printer what was moved or deleted on the PC. `here`: relpath -> sig of
        every gcode file on the PC now.

        - A moved/renamed file (same size and time elsewhere in the folder) goes only once its new
          place has been sent.
        - Held back instead of deleted: files already gone when this feature arrived, and a lot of
          files vanishing at once. Pull now reports them ("gone") and the Files tab asks.
        - The printer's copy is left alone if it isn't the one this PC sent (other size)."""
        gone = {rel for rel in self.state if not rel.startswith("/") and rel not in here}
        places: dict = {}
        for rel, sig in here.items():
            places.setdefault(tuple(sig), []).append(rel)
        moved = {rel for rel in gone if tuple(self.state[rel]) in places}
        deleted = gone - moved
        held = set(self.state.get(HELD_KEY, [])) & deleted
        new = deleted - held
        if new and (first_look or not here or (len(new) > MASS_DELETE and len(new) > len(here))):
            log(f"{len(new)} files are gone from the PC folder; not deleting them on the printer without asking "
                "(press Pull now on the Files tab): " + ", ".join(sorted(new))[:1000])
            held |= new
        # seen missing twice (30 s apart), so a file being replaced isn't taken for a deleted one
        confirmed = gone - held if now_please else (gone - held) & self.missing
        self.missing = gone
        listings: dict = {}
        cleared = set()   # folders something was deleted from
        for rel in sorted(confirmed | (held if now_please else set())):
            sig = self.state[rel]
            if rel in moved and not any(self.state.get(p) == sig for p in places[tuple(sig)]):
                continue  # the new copy isn't on the printer yet
            folder, _, name = rel.rpartition("/")
            try:
                there = self.remote_files(folder, listings)
                if there is None:
                    continue  # printer off: try again later
                if name not in there or there[name] != sig[0]:
                    if name in there:
                        log(f"{rel} is gone from the PC, but the printer has a different file there - left alone")
                elif rel in held:
                    stats["gone"].append(rel)
                    continue
                else:
                    self.delete(rel, False)
                    cleared.add(folder)
                    stats["removed"] += 1
                    log(f"{'moved' if rel in moved else 'deleted'} on the PC: removed {rel} from the printer")
                self.state.pop(rel, None)
                self.missing.discard(rel)
                held.discard(rel)
            except Exception as e:  # e.g. it's printing
                stats["failed"] += 1
                stats["errors"].append(f"{rel}: {e}"[:300])
                log(f"removing {rel} failed, will retry: {e}")
        if held:
            self.state[HELD_KEY] = sorted(held)
        else:
            self.state.pop(HELD_KEY, None)
        for folder in sorted(cleared, key=len, reverse=True):
            self.remove_empty(root, folder)

    def remote_files(self, folder: str, listings: dict):
        """name -> size in a printer folder; {} if the folder is gone; None if the printer is off
        (SpoolSync then lists only what it keeps itself)."""
        if folder not in listings:
            try:
                out = self.browse(folder)
                listings[folder] = None if out.get("printer_offline") else {
                    f["name"]: f.get("size") for f in out.get("files", [])}
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise
                listings[folder] = {}
        return listings[folder]

    def remove_empty(self, root: Path, folder: str) -> None:
        """A folder moved or deleted on the PC: remove it on the printer once nothing is in it."""
        while folder and not (root / folder).exists():
            try:
                out = self.browse(folder)
                if out.get("printer_offline") or out.get("files") or out.get("dirs"):
                    return
                self.delete(folder, True)
                log(f"removed the empty folder {folder} from the printer")
            except Exception as e:
                log(f"couldn't remove the empty folder {folder}: {e}")
                return
            folder = folder.rpartition("/")[0]


def self_update(server: str, argv) -> None:
    """Replace this script with SpoolSync's current copy and restart it, if they differ."""
    try:
        with urllib.request.urlopen(server.rstrip("/") + "/orca-tools/spoolsync-orca-sync.py", timeout=10) as r:
            raw = r.read()
        me = Path(__file__)
        new = raw.decode("utf-8")
        if "def main(" not in new or raw == me.read_bytes():
            return
        compile(new, str(me), "exec")
        me.write_bytes(raw)  # bytes as served (no CRLF on Windows) so its hash matches /orca-tools/version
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


def check_cmd_text(pyw: str, server: str, token: str | None) -> str:
    """spoolsync-check.cmd: what Orca's post-processing line runs on this PC. The line itself is
    the same on every PC (Orca's cloud syncs it); this file holds this PC's Python, server, token."""
    tok = f" --token {token}" if token else ""
    return ("@echo off\r\n"
            "rem SpoolSync export check for OrcaSlicer, written by the SpoolSync helper. Never blocks if Python is gone.\r\n"
            f'if not exist "{pyw}" exit /b 0\r\n'
            f'"{pyw}" "%~dp0spoolsync-check.py" --server {server}{tok} %*\r\n'
            "exit /b %errorlevel%\r\n")


def write_check_cmd(server: str, token: str | None, folder: Path | None = None, exe: str | None = None) -> bool:
    """Keep spoolsync-check.cmd next to this script up to date (Windows only). True if written."""
    if os.name != "nt" and folder is None:
        return False
    exe = exe or sys.executable
    pyw = str(Path(exe).with_name("pythonw.exe")) if Path(exe).with_name("pythonw.exe").exists() else exe
    target = (folder or Path(__file__).resolve().parent) / "spoolsync-check.cmd"
    text = check_cmd_text(pyw, server, token)
    try:
        if target.exists() and target.read_bytes() == text.encode("mbcs" if os.name == "nt" else "utf-8", "replace"):
            return False
        target.write_bytes(text.encode("mbcs" if os.name == "nt" else "utf-8", "replace"))
        return True
    except OSError:
        return False


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Sync SpoolSync filaments into OrcaSlicer.")
    ap.add_argument("--server", required=True)
    ap.add_argument("--token", default=os.environ.get("SPOOLSYNC_TOKEN") or None)
    ap.add_argument("--orca-dir", default=None, help="OrcaSlicer settings folder (default: the usual place)")
    ap.add_argument("--interval", type=float, default=30)
    ap.add_argument("--once", action="store_true")
    args = ap.parse_args(argv)

    root = Path(args.orca_dir) if args.orca_dir else orca_root()
    if write_check_cmd(args.server, args.token):
        log("wrote spoolsync-check.cmd (Orca's export check)")
    last_self_check = 0.0
    failing = False
    gcode = GcodeSync(args.server, args.token, settings_path().with_name("gcode-sync-state.json"))
    pulled = None  # the last "Pull now" request number handled (None = not asked yet)
    while True:
        try:
            data = fetch(args.server, args.token)
            # every loop: also puts back files Orca's cloud sync replaced (cheap - ~20 small files)
            stats = apply(data, filament_dirs(root))
            folder = load_json(settings_path()).get("gcode_folder")
            if folder and not args.once:
                gcode.run(Path(folder))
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
        # sleep until the next loop, but answer "Pull now" on the Files tab within ~3 s
        end = time.time() + args.interval
        while time.time() < end:
            pulled = pull_if_asked(args.server, args.token, gcode, pulled)
            time.sleep(min(3.0, max(0.0, end - time.time())))


def pull_if_asked(server: str, token: str | None, gcode: "GcodeSync", pulled):
    """Run the gcode folder sync now if SpoolSync's Files tab asked (Pull now). Returns the
    request number handled. The first check only learns the current number."""
    try:
        st = _get_json(server, token, "/api/files/pull?helper=1")
    except Exception:
        return pulled
    req = int(st.get("request") or 0)
    if pulled is None or req <= pulled:
        return req  # first look, nothing new, or SpoolSync restarted (its count starts at 0 again)
    folder = load_json(settings_path()).get("gcode_folder")
    if folder:
        stats = gcode.run(Path(folder), now_please=True)
    else:
        stats = {"uploaded": 0, "already_there": 0, "failed": 1,
                 "errors": ["no gcode folder set on this PC (SPOOLSYNC_GCODE_DIR when installing)"]}
    try:
        _post_json(server, token, "/api/files/pull/done", {"request": req, **stats})
    except Exception as e:
        log(f"couldn't report the pull: {e}")
    log(f"pull now: {stats['uploaded']} uploaded, {stats.get('removed', 0)} removed, {stats['failed']} failed")
    return req


def _post_json(server: str, token: str | None, path: str, body: dict) -> dict:
    req = urllib.request.Request(server.rstrip("/") + path, data=json.dumps(body).encode(), method="POST")
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read())


if __name__ == "__main__":
    sys.exit(main())
