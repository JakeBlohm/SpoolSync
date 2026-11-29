"""The printer's gcode files: browse, upload, move/rename, delete, new folder, print.

`MoonrakerFiles` talks to the K2's Moonraker file API. `LocalFiles` keeps files in a local
folder with the same interface - used with the fake adapter (tests, demo).
Paths are relative to the gcodes root ("Jess/Utility/box.gcode"); ".." is refused.
"""
from __future__ import annotations

import shutil
import time
from pathlib import Path, PurePosixPath
from urllib.parse import quote

import httpx

GCODE_EXT = (".gcode", ".g", ".gco", ".bgcode", ".3mf")


class FilesError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def clean_path(path: str, allow_root: bool = True) -> str:
    raw = (path or "").replace("\\", "/").strip().strip("/")
    if not raw:
        if allow_root:
            return ""
        raise FilesError("path is required")
    parts = PurePosixPath(raw).parts
    if any(p in ("..", ".") or p.startswith("~") for p in parts):
        raise FilesError("bad path")
    return "/".join(parts)


def clean_name(name: str) -> str:
    name = (name or "").strip()
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        raise FilesError("bad name")
    return name


def _sha256_and_size(fileobj) -> tuple[str, int | None]:
    """Hash a seekable upload without keeping it in memory, then rewind it."""
    import hashlib

    h = hashlib.sha256()
    try:
        start = fileobj.tell()
    except (AttributeError, OSError):
        return "", None
    size = 0
    for chunk in iter(lambda: fileobj.read(1 << 20), b""):
        h.update(chunk)
        size += len(chunk)
    fileobj.seek(start)
    return h.hexdigest(), size


def _join(*parts: str) -> str:
    return "/".join(p for p in parts if p)


class MoonrakerFiles:
    kind = "moonraker"

    def __init__(self, base_url: str, client: httpx.Client | None = None):
        self._base = base_url.rstrip("/")
        self._client = client or httpx.Client(timeout=httpx.Timeout(15.0, write=600.0, read=60.0))

    def _req(self, method: str, path: str, **kw) -> httpx.Response:
        try:
            r = self._client.request(method, self._base + path, **kw)
        except httpx.HTTPError as e:
            raise FilesError(f"printer unreachable ({type(e).__name__})", 502)
        if r.status_code >= 400:
            try:
                msg = r.json()["error"]["message"]
            except Exception:
                msg = f"printer said HTTP {r.status_code}"
            raise FilesError(msg, 404 if r.status_code == 404 else 400)
        return r

    def list(self, path: str = "") -> dict:
        path = clean_path(path)
        r = self._req("GET", "/server/files/directory?extended=true&path=" + quote(_join("gcodes", path)))
        result = r.json().get("result", {})
        dirs = [
            {"name": d.get("dirname", ""), "modified": d.get("modified"), "size": d.get("size", 0)}
            for d in result.get("dirs", [])
            if d.get("dirname") and not d["dirname"].startswith(".")
        ]
        files = []
        for f in result.get("files", []):
            name = f.get("filename", "")
            if not name or name.startswith("."):
                continue
            files.append({
                "name": name,
                "size": f.get("size", 0),
                "modified": f.get("modified"),
                "estimated_time": f.get("estimated_time"),
                "filament_weight": f.get("filament_weight_total"),
                "has_thumbnail": bool(f.get("thumbnails")),
            })
        return _sorted(path, dirs, files)

    def metadata(self, path: str) -> dict:
        path = clean_path(path, allow_root=False)
        r = self._req("GET", "/server/files/metadata?filename=" + quote(path))
        return r.json().get("result", {})

    def thumbnail(self, path: str) -> tuple[bytes, str] | None:
        meta = self.metadata(path)
        thumbs = [t for t in meta.get("thumbnails") or [] if t.get("relative_path")]
        if not thumbs:
            return None
        best = max(thumbs, key=lambda t: (t.get("width") or 0) * (t.get("height") or 0))
        folder = str(PurePosixPath(path).parent)
        rel = _join("" if folder == "." else folder, best["relative_path"])
        r = self._req("GET", "/server/files/gcodes/" + quote(rel))
        return r.content, r.headers.get("content-type", "image/png")

    def download(self, path: str):
        path = clean_path(path, allow_root=False)
        r = self._req("GET", "/server/files/gcodes/" + quote(path))
        return r.content

    def read_ends(self, path: str, head: int, tail: int) -> tuple[bytes, bytes]:
        """The first `head` and last `tail` bytes (HTTP Range), for reading a gcode's comments."""
        path = clean_path(path, allow_root=False)
        url = "/server/files/gcodes/" + quote(path)
        a = self._req("GET", url, headers={"Range": f"bytes=0-{head - 1}"}).content[:head]
        b = self._req("GET", url, headers={"Range": f"bytes=-{tail}"}).content[-tail:]
        return a, b

    def upload(self, folder: str, name: str, fileobj) -> dict:
        """Upload (replacing a file with the same name). Sends a sha256 so Moonraker rejects a
        damaged upload, and checks the printer ended up with this exact file at this exact name."""
        folder = clean_path(folder)
        name = clean_name(name)
        target = _join(folder, name)
        digest, size = _sha256_and_size(fileobj)
        # Replace = delete, then upload. Writing over the old file in place left the K2's screen
        # listing both the old and the new one (29 Nov, Others/Dad/Back_FIX). Deleting first
        # makes the printer drop the old entry. A file that's printing can't be deleted, so its
        # replacement fails with the printer's message instead of making a second copy.
        try:
            exists = self.metadata(target).get("size") is not None
        except FilesError:
            exists = False
        if exists:
            try:
                self._req("DELETE", "/server/files/gcodes/" + quote(target))
            except FilesError as e:
                if e.status != 404:
                    raise FilesError(f"can't replace {name} on the printer: {e}", e.status)
        data = {"root": "gcodes"}
        if digest:
            data["checksum"] = digest
        if folder:
            data["path"] = folder
        r = self._req("POST", "/server/files/upload", data=data, files={"file": (name, fileobj)})
        try:
            body = r.json()
            item = (body.get("result") or body).get("item") or {}
            got = str(item.get("path") or "")
        except Exception:
            got = ""
        got = got[len("gcodes/"):] if got.startswith("gcodes/") else got
        if got and got != target:
            # the printer saved it under another name (e.g. kept the old file) - put it in place
            try:
                self._req("DELETE", "/server/files/gcodes/" + quote(target))
            except FilesError as e:
                if e.status != 404:
                    raise
            self._req("POST", "/server/files/move",
                      json={"source": _join("gcodes", got), "dest": _join("gcodes", target)})
        try:
            on_printer = self.metadata(target).get("size")
        except FilesError:
            on_printer = None
        if on_printer is not None and size is not None and int(on_printer) != size:
            raise FilesError(f"the printer has {on_printer} bytes of {name}, the upload was {size} - try again", 502)
        return {"path": target, "size": size}

    def mkdir(self, path: str) -> None:
        path = clean_path(path, allow_root=False)
        self._req("POST", "/server/files/directory", json={"path": _join("gcodes", path)})

    def move(self, source: str, dest: str) -> None:
        source = clean_path(source, allow_root=False)
        dest = clean_path(dest, allow_root=False)
        self._req("POST", "/server/files/move",
                  json={"source": _join("gcodes", source), "dest": _join("gcodes", dest)})

    def delete(self, path: str, is_dir: bool) -> None:
        path = clean_path(path, allow_root=False)
        if is_dir:
            self._req("DELETE", "/server/files/directory?force=true&path=" + quote(_join("gcodes", path)))
        else:
            self._req("DELETE", "/server/files/gcodes/" + quote(path))

    def print(self, path: str) -> None:
        path = clean_path(path, allow_root=False)
        self._req("POST", "/printer/print/start?filename=" + quote(path))


class LocalFiles:
    kind = "local"

    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.printed: list[str] = []

    def _p(self, path: str, allow_root: bool = True) -> Path:
        return self.root / clean_path(path, allow_root)

    def list(self, path: str = "") -> dict:
        folder = self._p(path)
        if not folder.is_dir():
            raise FilesError("folder not found", 404)
        dirs, files = [], []
        for child in folder.iterdir():
            if child.name.startswith("."):
                continue
            st = child.stat()
            if child.is_dir():
                dirs.append({"name": child.name, "modified": st.st_mtime, "size": 0})
            else:
                files.append({"name": child.name, "size": st.st_size, "modified": st.st_mtime,
                              "estimated_time": None, "filament_weight": None, "has_thumbnail": False})
        return _sorted(clean_path(path), dirs, files)

    def metadata(self, path: str) -> dict:
        p = self._p(path, False)
        if not p.is_file():
            raise FilesError("file not found", 404)
        return {"filename": clean_path(path), "size": p.stat().st_size}

    def thumbnail(self, path: str):
        return None

    def download(self, path: str) -> bytes:
        p = self._p(path, False)
        if not p.is_file():
            raise FilesError("file not found", 404)
        return p.read_bytes()

    def read_ends(self, path: str, head: int, tail: int) -> tuple[bytes, bytes]:
        p = self._p(path, False)
        if not p.is_file():
            raise FilesError("file not found", 404)
        with open(p, "rb") as fh:
            a = fh.read(head)
            fh.seek(max(0, p.stat().st_size - tail))
            return a, fh.read(tail)

    def upload(self, folder: str, name: str, fileobj) -> dict:
        target = self._p(folder) / clean_name(name)
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "wb") as out:
            shutil.copyfileobj(fileobj, out)
        return {"path": _join(clean_path(folder), clean_name(name))}

    def mkdir(self, path: str) -> None:
        p = self._p(path, False)
        if p.exists():
            raise FilesError("already exists")
        p.mkdir(parents=True)

    def move(self, source: str, dest: str) -> None:
        src, dst = self._p(source, False), self._p(dest, False)
        if not src.exists():
            raise FilesError("not found", 404)
        if dst.exists():
            raise FilesError("already exists")
        if dst.resolve().is_relative_to(src.resolve()) and src.is_dir():
            raise FilesError("can't move a folder into itself")
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.rename(dst)

    def delete(self, path: str, is_dir: bool) -> None:
        p = self._p(path, False)
        if not p.exists():
            raise FilesError("not found", 404)
        if p.is_dir():
            shutil.rmtree(p)
        else:
            p.unlink()

    def print(self, path: str) -> None:
        if not self._p(path, False).is_file():
            raise FilesError("file not found", 404)
        self.printed.append(clean_path(path))


def _sorted(path: str, dirs: list, files: list) -> dict:
    dirs.sort(key=lambda d: d["name"].lower())
    files.sort(key=lambda f: -(f.get("modified") or 0))
    return {"path": path, "dirs": dirs, "files": files, "time": time.time()}


def make_files(adapter, data_dir: Path):
    url = getattr(adapter, "_url", None)
    if getattr(adapter, "name", "") == "moonraker" and callable(url):
        return MoonrakerFiles(url(""))
    return LocalFiles(Path(data_dir) / "gcodes")
