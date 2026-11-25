"""Copy the K2's own timelapse videos to SpoolSync.

The stock K2 records timelapses into /mnt/UDISK/creality/userdata/delay_image/video/. Its web
server (port 80) has a browsable /downloads/ folder whose "video" entry is a link to exactly that
folder (found with tools/probe_timelapse.py, 25 Nov 2026), so new videos are listed at
http://<printer>/downloads/video/ and downloaded from there - no root needed.

Each new video is downloaded to <data>/timelapses/, checked (size matches the listing), recorded
in the `timelapses` table and linked to the print it belongs to (closest print that ended before
the video was written). Deleting from the printer needs a printer command that isn't known yet
(the web server only serves files) - see `delete_remote`.
"""
from __future__ import annotations

import re
import shutil
import sqlite3
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from html import unescape
from pathlib import Path

VIDEO_EXT = (".mp4", ".mkv", ".avi", ".mov", ".webm")
_ROW = re.compile(
    r'<a href="([^"]+)">([^<]*)</a>\s*</td>\s*<td[^>]*>([^<]*)</td>\s*<td[^>]*>([^<]*)</td>', re.I)


def parse_listing(html: str) -> list[dict]:
    """Entries of the printer's directory listing: name, modified (datetime|None), size (int|None)."""
    out = []
    for href, name, date, size in _ROW.findall(html):
        name = unescape(name).strip().rstrip("/")
        if name in ("", ".", "..") or href.startswith("?"):
            continue
        try:
            modified = datetime.strptime(date.strip(), "%Y-%m-%d %H:%M:%S")
        except ValueError:
            modified = None
        size = size.strip()
        out.append({"name": name, "href": unescape(href), "modified": modified,
                    "size": int(size) if size.isdigit() else None})
    return out


class TimelapseCopier:
    def __init__(self, host: str, data_dir: Path, opener=None, delete_after_copy: bool = True):
        self.host = host
        self.dir = Path(data_dir) / "timelapses"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.open = opener or (lambda url, timeout: urllib.request.urlopen(url, timeout=timeout))
        self.delete_after_copy = delete_after_copy
        self.last: dict = {}

    @property
    def base(self) -> str:
        return f"http://{self.host}/downloads/video/"

    def list_remote(self) -> list[dict]:
        with self.open(self.base, 10) as r:
            ctype = r.headers.get("Content-Type", "")
            body = r.read(2_000_000)
        if "html" not in ctype.lower():
            return []  # no folder yet: the printer hasn't saved a timelapse
        return [e for e in parse_listing(body.decode("utf-8", "replace"))
                if e["name"].lower().endswith(VIDEO_EXT)]

    def sync(self, conn: sqlite3.Connection) -> dict:
        """Copy every video not copied yet. Returns counts; never raises for one bad file."""
        stats = {"copied": 0, "skipped": 0, "failed": 0, "deleted_on_printer": 0, "errors": []}
        try:
            remote = self.list_remote()
        except Exception as e:  # printer off / unreachable
            stats["errors"].append(f"printer unreachable: {type(e).__name__}")
            self.last = stats
            return stats
        known = {r[0] for r in conn.execute("SELECT remote_name FROM timelapses")}
        for entry in remote:
            if entry["name"] in known:
                stats["skipped"] += 1
                continue
            try:
                path = self._download(entry)
                print_id = match_print(conn, entry["modified"], entry["name"])
                with conn:
                    conn.execute(
                        "INSERT INTO timelapses (remote_name, file, size, recorded_at, copied_at, print_id) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (entry["name"], path.name, path.stat().st_size,
                         entry["modified"].isoformat(timespec="seconds") if entry["modified"] else None,
                         datetime.now().isoformat(timespec="seconds"), print_id))
                stats["copied"] += 1
                if self.delete_after_copy and self.delete_remote(entry["name"]):
                    stats["deleted_on_printer"] += 1
            except Exception as e:
                stats["failed"] += 1
                stats["errors"].append(f"{entry['name']}: {e}")
        self.last = stats
        return stats

    def _download(self, entry: dict) -> Path:
        url = self.base + urllib.parse.quote(entry["name"])
        safe = re.sub(r'[\\/:*?"<>|]+', "_", entry["name"])
        target = self.dir / safe
        if target.exists():
            target = self.dir / f"{target.stem}-{datetime.now():%Y%m%d%H%M%S}{target.suffix}"
        tmp = target.with_suffix(target.suffix + ".part")
        with self.open(url, 60) as r, open(tmp, "wb") as out:
            expected = r.headers.get("Content-Length")
            shutil.copyfileobj(r, out, 1 << 20)
        size = tmp.stat().st_size
        want = entry["size"] if entry["size"] is not None else (int(expected) if expected and expected.isdigit() else None)
        if want is not None and size != want or size == 0:
            tmp.unlink(missing_ok=True)
            raise IOError(f"incomplete download ({size} of {want} bytes)")
        tmp.rename(target)
        return target

    def delete_remote(self, name: str) -> bool:
        """Delete a copied video from the printer. The command for this isn't known yet (the
        printer's web server is download-only), so videos stay on the printer for now."""
        return False


def match_print(conn: sqlite3.Connection, recorded: datetime | None, name: str = "") -> int | None:
    """The print a video belongs to: the latest print that started before the video was written
    and ended at most 3 h before it; else one whose file name appears in the video's name."""
    if recorded is not None:
        row = conn.execute(
            "SELECT id, ended_at FROM prints WHERE started_at <= ? ORDER BY started_at DESC LIMIT 1",
            (recorded.isoformat(timespec="seconds"),),
        ).fetchone()
        if row is not None:
            ended = row[1]
            if ended is None or datetime.fromisoformat(ended) >= recorded - timedelta(hours=3):
                return row[0]
    stem = Path(name).stem.lower()
    for pid, filename in conn.execute("SELECT id, filename FROM prints ORDER BY id DESC LIMIT 200"):
        base = Path(filename or "").stem.lower()
        if base and base in stem:
            return pid
    return None


def list_local(conn: sqlite3.Connection, limit: int = 200) -> list[dict]:
    rows = conn.execute(
        "SELECT t.id, t.remote_name, t.file, t.size, t.recorded_at, t.copied_at, t.print_id, p.filename "
        "FROM timelapses t LEFT JOIN prints p ON p.id = t.print_id ORDER BY COALESCE(t.recorded_at, t.copied_at) DESC LIMIT ?",
        (limit,),
    ).fetchall()
    return [{"id": r[0], "name": r[1], "file": r[2], "size": r[3], "recorded_at": r[4], "copied_at": r[5],
             "print_id": r[6], "print_file": r[7]} for r in rows]
