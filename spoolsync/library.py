"""Keep the printer's storage small: the newest N files stay on the printer, older ones move to
SpoolSync (the "library") and are still shown, printed, moved and deleted from the Files tab.

`ArchivingFiles` wraps the printer backend (MoonrakerFiles / LocalFiles) with the same interface:
- list(): the printer's files (on_printer=True) plus library files in that folder that aren't
  on the printer (on_printer=False - the UI shows a small "on SpoolSync only" icon);
- print()/download()/thumbnail()/metadata() fall back to the library; printing an archived file
  uploads it back to the printer first (it's then the newest, so it stays there);
- trim(keep, recent): the printer ends up holding exactly the newest `keep` files (newest = latest
  of upload time and last print): older ones are archived, archived ones now within the newest
  `keep` are put back; keep 0 puts everything back. A file is only deleted on the printer after
  its copy is on disk with the same size. The printing file is never touched.

Library layout: <data>/library/<path>, thumbnails in <data>/library/.thumbs/<path>.png, details
(size, times, estimates) in <data>/library/index.json.
"""
from __future__ import annotations

import json
import shutil
import threading
import time
from pathlib import Path, PurePosixPath

from .files import FilesError, _join, _sorted, clean_path

# bump when gcode_meta.parse learns something new, so cached files are read again
META_VERSION = 2


def _image_type(data: bytes) -> str:
    """'image/png' / 'image/jpeg' for real image bytes, else '' (a printer answering a missing
    thumbnail with a page or an empty body)."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    return ""


class ArchivingFiles:
    def __init__(self, backend, library_dir: Path):
        self.backend = backend
        self.kind = backend.kind
        self.dir = Path(library_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.last_trim: dict = {}

    # ---- library index --------------------------------------------------------------------------
    def _index_path(self) -> Path:
        return self.dir / "index.json"

    def _index(self) -> dict:
        try:
            return json.loads(self._index_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save_index(self, idx: dict) -> None:
        tmp = self._index_path().with_suffix(".tmp")
        tmp.write_text(json.dumps(idx, indent=1), encoding="utf-8")
        tmp.replace(self._index_path())

    def _lib(self, path: str) -> Path:
        return self.dir / clean_path(path, allow_root=False)

    def _thumb(self, path: str) -> Path:
        return self.dir / ".thumbs" / (clean_path(path, allow_root=False) + ".png")

    def archived(self, path: str) -> bool:
        path = clean_path(path, allow_root=False)
        return path in self._index() and self._lib(path).is_file()

    def _forget(self, path: str) -> None:
        with self._lock:
            idx = self._index()
            idx.pop(path, None)
            self._save_index(idx)
        self._lib(path).unlink(missing_ok=True)
        self._thumb(path).unlink(missing_ok=True)

    # ---- the backend interface -------------------------------------------------------------------
    def list(self, path: str = "") -> dict:
        path = clean_path(path)
        try:
            out = self.backend.list(path)
            offline = False
        except FilesError as e:
            if e.status == 404 and self._has_dir(path):
                out, offline = _sorted(path, [], []), False   # folder only in the library
            elif e.status >= 500:
                out, offline = _sorted(path, [], []), True    # printer off: still show the library
            else:
                raise
        for f in out["files"]:
            f["on_printer"] = True
        self._enrich(path, out["files"])
        names = {f["name"] for f in out["files"]}
        dirs = {d["name"] for d in out["dirs"]}
        prefix = path + "/" if path else ""
        for p, meta in self._index().items():
            if not p.startswith(prefix):
                continue
            rest = p[len(prefix):]
            if "/" in rest:
                top = rest.split("/", 1)[0]
                if top not in dirs:
                    dirs.add(top)
                    out["dirs"].append({"name": top, "modified": meta.get("modified"), "size": 0, "archived_only": True})
            elif rest not in names:
                out["files"].append({
                    "name": rest, "size": meta.get("size", 0), "modified": meta.get("modified"),
                    "estimated_time": meta.get("estimated_time"), "filament_weight": meta.get("filament_weight"),
                    "has_thumbnail": self._thumb(p).is_file(), "on_printer": False,
                    "archived_at": meta.get("archived_at"),
                })
        out = {**_sorted(path, out["dirs"], out["files"]), "printer_offline": offline}
        return out

    def _has_dir(self, path: str) -> bool:
        prefix = path + "/" if path else ""
        return any(p.startswith(prefix) for p in self._index())

    def metadata(self, path: str) -> dict:
        if self.archived(path):
            return {"filename": clean_path(path), **self._index().get(clean_path(path), {}), "on_printer": False}
        return self.backend.metadata(path)

    def thumbnail(self, path: str):
        if self.archived(path):
            t = self._thumb(path)
            return (t.read_bytes(), "image/png") if t.is_file() else None
        # our own copy first: read out of the gcode itself (see _enrich) - always a real image
        t = self._meta_thumb(path)
        if t.is_file():
            return t.read_bytes(), _image_type(t.read_bytes())
        try:
            found = self.backend.thumbnail(path)
        except FilesError:
            found = None
        if found and _image_type(found[0]):
            return found[0], _image_type(found[0])
        # not read yet (or read before thumbnails were kept): read the gcode's header now
        return self._thumb_from_gcode(path)

    def _thumb_from_gcode(self, path: str):
        if not hasattr(self.backend, "read_ends") or not str(path).lower().endswith((".gcode", ".gco", ".g")):
            return None
        from . import gcode_meta

        try:  # the listing already read this file and found no thumbnail in it
            entry = json.loads(self._meta_path().read_text(encoding="utf-8")).get(clean_path(path, allow_root=False))
            if entry and entry.get("thumb") is False:
                return None
        except (OSError, ValueError):
            pass
        try:
            head, _ = self.backend.read_ends(clean_path(path, allow_root=False), gcode_meta.HEAD_BYTES, 1)
        except Exception:
            return None
        img = gcode_meta.thumbnail(head.decode("utf-8", "replace"))
        if not img:
            return None
        t = self._meta_thumb(path)
        try:
            t.parent.mkdir(parents=True, exist_ok=True)
            t.write_bytes(img)
        except OSError:
            pass
        return img, _image_type(img)

    # ---- details read out of the gcode (the K2's file list has no time / filament / thumbnail)
    def _meta_path(self) -> Path:
        return self.dir / ".meta" / "index.json"

    def _meta_thumb(self, path: str) -> Path:
        return self.dir / ".meta" / "thumbs" / (clean_path(path, allow_root=False) + ".png")

    def _enrich(self, folder: str, files: list, budget: int = 25) -> None:
        """Fill in print time, filament and thumbnail from each file's own comments. Read once per
        file version (path + size + modified), then cached; at most `budget` new reads per listing."""
        if not hasattr(self.backend, "read_ends"):
            return
        from . import gcode_meta

        try:
            cache = json.loads(self._meta_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cache = {}
        changed = False
        for f in files:
            p = _join(folder, f["name"])
            key = f"{META_VERSION}|{f.get('size')}|{f.get('modified')}"
            entry = cache.get(p)
            if entry is None or entry.get("key") != key:
                if budget <= 0 or not str(f["name"]).lower().endswith((".gcode", ".gco", ".g")):
                    continue
                budget -= 1
                try:
                    head, tail = self.backend.read_ends(p, gcode_meta.HEAD_BYTES, gcode_meta.TAIL_BYTES)
                except Exception:
                    continue
                head_t, tail_t = head.decode("utf-8", "replace"), tail.decode("utf-8", "replace")
                entry = {"key": key, "meta": gcode_meta.parse(head_t, tail_t)}
                png = gcode_meta.thumbnail(head_t)
                t = self._meta_thumb(p)
                if png:
                    t.parent.mkdir(parents=True, exist_ok=True)
                    t.write_bytes(png)
                else:
                    t.unlink(missing_ok=True)
                entry["thumb"] = bool(png)
                cache[p] = entry
                changed = True
            meta = entry.get("meta") or {}
            for k, v in meta.items():
                if f.get(k) in (None, "", 0, []):
                    f[k] = v
            if entry.get("thumb"):
                f["has_thumbnail"] = True
        if changed:
            self._meta_path().parent.mkdir(parents=True, exist_ok=True)
            tmp = self._meta_path().with_suffix(".tmp")
            tmp.write_text(json.dumps(cache), encoding="utf-8")
            tmp.replace(self._meta_path())

    def read_ends(self, path: str, head: int, tail: int) -> tuple[bytes, bytes]:
        if self.archived(path):
            data = self._lib(path).read_bytes()
            return data[:head], data[-tail:] if tail else b""
        return self.backend.read_ends(path, head, tail)

    def download(self, path: str):
        if self.archived(path):
            return self._lib(path).read_bytes()
        return self.backend.download(path)

    def upload(self, folder: str, name: str, fileobj) -> dict:
        res = self.backend.upload(folder, name, fileobj)
        p = clean_path(res.get("path", _join(clean_path(folder), name)), allow_root=False)
        if p in self._index():
            self._forget(p)  # the new upload replaces the archived copy
        return res

    def mkdir(self, path: str) -> None:
        self.backend.mkdir(path)

    def move(self, source: str, dest: str) -> None:
        source = clean_path(source, allow_root=False)
        dest = clean_path(dest, allow_root=False)
        moved = False
        try:
            self.backend.move(source, dest)
            moved = True
        except FilesError as e:
            if e.status != 404 or not (self.archived(source) or self._has_dir(source)):
                raise
        with self._lock:  # move archived copies along (a file, or everything under a folder)
            idx = self._index()
            changed = False
            for p in list(idx):
                if p == source or p.startswith(source + "/"):
                    np = dest + p[len(source):]
                    for old, new in ((self._lib(p), self._lib(np)), (self._thumb(p), self._thumb(np))):
                        if old.is_file():
                            new.parent.mkdir(parents=True, exist_ok=True)
                            old.replace(new)
                    idx[np] = idx.pop(p)
                    changed = True
            if changed:
                self._save_index(idx)
        if not moved and not changed:
            raise FilesError("not found", 404)

    def delete(self, path: str, is_dir: bool) -> None:
        path = clean_path(path, allow_root=False)
        removed = False
        try:
            self.backend.delete(path, is_dir)
            removed = True
        except FilesError as e:
            # some printers answer 400 (not 404) for a file that isn't there - fine when the
            # file only lives in the library
            if e.status != 404 and not (path in self._index() or (is_dir and self._has_dir(path))):
                raise
        with self._lock:
            idx = self._index()
            gone = [p for p in idx if p == path or (is_dir and p.startswith(path + "/"))]
            for p in gone:
                idx.pop(p)
                self._lib(p).unlink(missing_ok=True)
                self._thumb(p).unlink(missing_ok=True)
            if gone:
                self._save_index(idx)
        if is_dir:
            shutil.rmtree(self.dir / path, ignore_errors=True)
            shutil.rmtree(self.dir / ".thumbs" / path, ignore_errors=True)
        if not removed and not gone:
            raise FilesError("not found", 404)

    def print(self, path: str) -> None:
        self.ensure_on_printer(path)
        self.backend.print(clean_path(path, allow_root=False))

    def ensure_on_printer(self, path: str) -> str:
        """Put an archived file back on the printer before something else starts it."""
        path = clean_path(path, allow_root=False)
        if self.archived(path):
            self.restore(path)
        return path

    def restore(self, path: str) -> None:
        """Put an archived file back on the printer (then it's no longer archived)."""
        path = clean_path(path, allow_root=False)
        folder = str(PurePosixPath(path).parent)
        folder = "" if folder == "." else folder
        with open(self._lib(path), "rb") as fh:
            self.backend.upload(folder, PurePosixPath(path).name, fh)
        self._forget(path)

    # ---- keep the printer small --------------------------------------------------------------------
    def _walk(self, path: str = "") -> list[tuple[str, dict]]:
        out = []
        listing = self.backend.list(path)
        for f in listing["files"]:
            out.append((_join(path, f["name"]), f))
        for d in listing["dirs"]:
            out.extend(self._walk(_join(path, d["name"])))
        return out

    def trim(self, keep: int, recent: dict | None = None, protect: set | None = None) -> dict:
        """Make the printer hold exactly the newest `keep` files (0 = all of them).
        Newest = latest of upload time and last print (`recent`: path -> epoch). Files past the
        newest `keep` move to the library; archived files that are now within it go back."""
        stats = {"archived": 0, "restored": 0, "kept": 0, "failed": 0, "freed_bytes": 0, "errors": []}
        recent = recent or {}
        protect = {clean_path(p) for p in (protect or set()) if p}
        on_printer = self._walk("")
        here = {p for p, _ in on_printer}
        idx = self._index()
        items = [(p, max(f.get("modified") or 0, recent.get(p, 0)), True, f) for p, f in on_printer]
        items += [(p, max(m.get("modified") or 0, recent.get(p, 0)), False, m) for p, m in idx.items()
                  if p not in here and self._lib(p).is_file()]
        items.sort(key=lambda it: -it[1])
        cut = len(items) if keep <= 0 else keep
        # first free space: move the old ones off ...
        for path, _, printer, f in items[cut:]:
            if not printer or path in protect:
                continue
            try:
                self._archive(path, f)
                stats["archived"] += 1
                stats["freed_bytes"] += f.get("size") or 0
            except Exception as e:
                stats["failed"] += 1
                stats["errors"].append(f"{path}: {e}")
        # ... then put back archived files that are now among the newest
        for path, _, printer, _m in items[:cut]:
            if printer:
                continue
            try:
                self.restore(path)
                stats["restored"] += 1
            except Exception as e:
                stats["failed"] += 1
                stats["errors"].append(f"{path}: {e}")
        stats["kept"] = sum(1 for it in items[:cut])
        stats["at"] = time.time()
        self.last_trim = stats
        return stats

    def has_archive(self) -> bool:
        return bool(self._index())

    def _archive(self, path: str, f: dict) -> None:
        data = self.backend.download(path)
        if f.get("size") and len(data) != f["size"]:
            raise IOError(f"download incomplete ({len(data)} of {f['size']} bytes)")
        target = self._lib(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".part")
        tmp.write_bytes(data)
        if tmp.stat().st_size != len(data):
            tmp.unlink(missing_ok=True)
            raise IOError("couldn't write the copy")
        tmp.replace(target)
        try:
            thumb = self.backend.thumbnail(path) if f.get("has_thumbnail") else None
            if thumb:
                t = self._thumb(path)
                t.parent.mkdir(parents=True, exist_ok=True)
                t.write_bytes(thumb[0])
        except Exception:
            pass  # a missing thumbnail is fine
        with self._lock:
            idx = self._index()
            idx[path] = {"size": len(data), "modified": f.get("modified"), "archived_at": time.time(),
                         "estimated_time": f.get("estimated_time"), "filament_weight": f.get("filament_weight")}
            self._save_index(idx)
        self.backend.delete(path, False)  # only now: the copy is safe on disk


def recent_prints(conn) -> dict:
    """path -> latest print start (epoch) from SpoolSync's print history."""
    from datetime import datetime

    out: dict = {}
    for filename, started in conn.execute("SELECT filename, MAX(started_at) FROM prints GROUP BY filename"):
        if not filename or not started:
            continue
        try:
            out[clean_path(filename)] = datetime.fromisoformat(started).timestamp()
        except (ValueError, FilesError):
            continue
    return out
