"""Copy the K2's own timelapse videos to SpoolSync, then delete them on the printer.

The stock K2 records timelapses into /mnt/UDISK/creality/userdata/delay_image/video/<id>.mp4.
- List: the printer's port-9999 websocket, {"method":"get","params":{"reqElapseVideoList":1}} -
  the same list the Creality app shows (videoname, video path, size, starttime, printtime,
  gcodename, printId). The web server's /downloads/video/ folder can't be listed (25 Nov 2026),
  so the HTML listing is only a fallback.
- Download: http://<printer>/downloads/video/<videoname> (port 80, no root needed).
- Delete: {"method":"set","params":{"ctrlVideoFiles":{"cmd":"remove","printId":..,"file":<path>}}}
  (the app's own delete), sent only after the copy is complete (size equals the printer's).
API source: github.com/Erinell/Creality-K2-websocket API.md.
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
    def __init__(self, host: str, data_dir: Path, opener=None, delete_after_copy: bool = True, link=None):
        self.host = host
        if link is None:
            from .creality_link import CrealityLink

            link = CrealityLink(host)
        self.link = link
        self.dir = Path(data_dir) / "timelapses"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.open = opener or (lambda url, timeout: urllib.request.urlopen(url, timeout=timeout))
        self.delete_after_copy = delete_after_copy
        self.last: dict = {}

    @property
    def base(self) -> str:
        return f"http://{self.host}/downloads/video/"

    def list_remote(self) -> list[dict]:
        """Videos on the printer: from its websocket list, else the web folder listing."""
        try:
            items = self.link.video_list()
        except Exception:
            items = None
        if items is not None:
            out = []
            for v in items:
                name = v.get("videoname") or Path(v.get("video", "")).name
                if not name:
                    continue
                start, ptime = v.get("starttime"), v.get("printtime")
                when = None
                if isinstance(start, (int, float)) and start > 0:
                    when = datetime.fromtimestamp(start + (ptime if isinstance(ptime, (int, float)) else 0))
                size = v.get("size")
                out.append({"name": name, "path": v.get("video") or "", "modified": when,
                            "size": int(size) if isinstance(size, (int, float)) and size > 0 else None,
                            "gcode": v.get("gcodename") or Path(v.get("name", "")).name,
                            "print_id": v.get("printId") or ""})
            if out:
                return out
        return self._list_html()

    def _list_html(self) -> list[dict]:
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
                # copied before but still on the printer (delete failed / was off): try again
                if self.delete_after_copy and entry.get("path") and self.delete_remote(entry):
                    stats["deleted_on_printer"] += 1
                stats["skipped"] += 1
                continue
            try:
                path = self._download(entry)
                print_id = match_print(conn, entry["modified"], entry.get("gcode") or entry["name"])
                with conn:
                    conn.execute(
                        "INSERT INTO timelapses (remote_name, file, size, recorded_at, copied_at, print_id) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (entry["name"], path.name, path.stat().st_size,
                         entry["modified"].isoformat(timespec="seconds") if entry["modified"] else None,
                         datetime.now().isoformat(timespec="seconds"), print_id))
                stats["copied"] += 1
                if self.delete_after_copy and self.delete_remote(entry):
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

    def delete_remote(self, entry: dict) -> bool:
        """Delete a copied video on the printer, then check it's gone from the printer's list."""
        path = entry.get("path")
        if not path:
            return False  # only known from the web listing - no path to give the printer
        try:
            self.link.remove_video(path, entry.get("print_id", ""))
            names = {v.get("videoname") or Path(v.get("video", "")).name for v in self.link.video_list()}
        except Exception:
            return False
        return entry["name"] not in names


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
