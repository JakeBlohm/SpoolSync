import io
import os
import time

import pytest

from spoolsync.files import FilesError, LocalFiles
from spoolsync.library import ArchivingFiles


def make(tmp_path, names):
    printer = LocalFiles(tmp_path / "printer")
    now = time.time()
    for i, name in enumerate(names):  # first name = oldest
        p = printer.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(name.encode() * 3)
        os.utime(p, (now - 1000 + i, now - 1000 + i))
    return printer, ArchivingFiles(printer, tmp_path / "library")


def test_trim_keeps_newest_and_lists_archived(tmp_path):
    printer, lib = make(tmp_path, ["old.gcode", "Jess/cat.gcode", "new.gcode"])
    s = lib.trim(2)
    assert s["archived"] == 1 and s["kept"] == 2
    assert not (printer.root / "old.gcode").exists()
    root = lib.list("")
    files = {f["name"]: f["on_printer"] for f in root["files"]}
    assert files == {"old.gcode": False, "new.gcode": True}
    assert lib.download("old.gcode") == b"old.gcode" * 3


def test_recent_print_counts_as_new(tmp_path):
    printer, lib = make(tmp_path, ["old.gcode", "mid.gcode", "new.gcode"])
    lib.trim(2, recent={"old.gcode": time.time()})
    assert (printer.root / "old.gcode").exists() and not (printer.root / "mid.gcode").exists()


def test_print_archived_uploads_it_back(tmp_path):
    printer, lib = make(tmp_path, ["Jess/old.gcode", "a.gcode", "b.gcode"])
    lib.trim(2)
    assert {d["name"] for d in lib.list("")["dirs"]} == {"Jess"}           # folder only in the library
    assert [f["on_printer"] for f in lib.list("Jess")["files"]] == [False]
    lib.print("Jess/old.gcode")
    assert printer.printed == ["Jess/old.gcode"]
    assert (printer.root / "Jess" / "old.gcode").read_bytes() == b"Jess/old.gcode" * 3
    assert not lib.archived("Jess/old.gcode")


def test_delete_and_move_archived(tmp_path):
    printer, lib = make(tmp_path, ["x.gcode", "y.gcode", "z.gcode"])
    lib.trim(1)
    lib.move("x.gcode", "Old/x2.gcode")
    assert lib.archived("Old/x2.gcode") and not lib.archived("x.gcode")
    lib.delete("Old/x2.gcode", False)
    assert not lib.archived("Old/x2.gcode")
    with pytest.raises(FilesError):
        lib.delete("nope.gcode", False)


def test_protected_and_upload_replaces_archive(tmp_path):
    printer, lib = make(tmp_path, ["printing.gcode", "b.gcode", "c.gcode"])
    lib.trim(1, protect={"printing.gcode"})
    assert (printer.root / "printing.gcode").exists() and lib.archived("b.gcode")
    lib.upload("", "b.gcode", io.BytesIO(b"v2"))
    assert not lib.archived("b.gcode") and (printer.root / "b.gcode").read_bytes() == b"v2"


def test_bad_download_keeps_printer_copy(tmp_path):
    printer, lib = make(tmp_path, ["a.gcode", "b.gcode"])
    real = printer.download
    printer.download = lambda p: real(p)[:-1]  # short read
    s = lib.trim(1)
    assert s["failed"] == 1 and (printer.root / "a.gcode").exists() and not lib.archived("a.gcode")


def test_api_keep_and_tidy(client):
    r = client.post("/api/files/keep", json={"keep_on_printer": 1})
    assert r.status_code == 200
    files = client.app.state.files
    for n in ("a.gcode", "b.gcode"):
        client.post("/api/files/upload", data={"path": ""}, files={"file": (n, b"G28")})
    r = client.post("/api/files/tidy")
    assert r.status_code == 200 and r.json()["archived"] == 1
    listing = client.get("/api/files").json()
    assert listing["keep_on_printer"] == 1
    assert sorted(f["on_printer"] for f in listing["files"]) == [False, True]


def test_raising_keep_puts_newest_back_and_zero_restores_all(tmp_path):
    printer, lib = make(tmp_path, ["a.gcode", "b.gcode", "c.gcode", "d.gcode"])
    assert lib.trim(1)["archived"] == 3
    s = lib.trim(3)
    assert s["restored"] == 2 and s["archived"] == 0
    assert (printer.root / "c.gcode").exists() and (printer.root / "b.gcode").exists()
    assert lib.archived("a.gcode")
    s = lib.trim(0)
    assert s["restored"] == 1 and not lib.has_archive()
    assert sorted(p.name for p in printer.root.iterdir()) == ["a.gcode", "b.gcode", "c.gcode", "d.gcode"]
    assert lib.trim(3)["archived"] == 1  # back down again
