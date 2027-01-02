"""PC gcode folder: files moved or deleted on the PC follow on the server (SPEC 25)."""
from __future__ import annotations

import os
import shutil
import time
import urllib.error

import pytest

from spoolsync.files import LocalFiles
from spoolsync.library import ArchivingFiles
from tests.test_orca_profiles import _sync_module


class Rig:
    def __init__(self, tmp_path):
        self.m = _sync_module()
        self.tmp = tmp_path
        self.pc = tmp_path / "K2"
        self.pc.mkdir()
        self.printer = LocalFiles(tmp_path / "printer")
        self.files = ArchivingFiles(self.printer, tmp_path / "library")
        self.t = time.time() - 1000
        self.offline = False
        self.start()

    def start(self):
        def upload(folder, f):
            with open(f, "rb") as fh:
                self.files.upload(folder, f.name, fh)

        def browse(folder):
            try:
                return dict(self.files.list(folder), printer_offline=self.offline)
            except Exception as e:
                raise urllib.error.HTTPError("u", e.status, str(e), None, None)

        self.g = self.m.GcodeSync("http://s", None, self.tmp / "state.json", uploader=upload,
                                  lister=lambda folder: {}, browser=browse,
                                  deleter=lambda p, d: self.files.delete(p, d))

    def put(self, *rels):
        for rel in rels:
            p = self.pc / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(rel.encode())
            self.t += 1
            os.utime(p, (self.t, self.t))

    def sync(self):
        self.g.run(self.pc)
        return self.g.run(self.pc)

    def remote(self):
        r = self.printer.root
        return sorted(p.relative_to(r).as_posix() for p in r.rglob("*") if p.is_file())


@pytest.fixture
def rig(tmp_path):
    r = Rig(tmp_path)
    r.put("Jess/a.gcode", "Jess/b.gcode", "c.gcode")
    r.sync()
    assert r.remote() == ["Jess/a.gcode", "Jess/b.gcode", "c.gcode"]
    return r


def test_delete_and_move_follow(rig):
    (rig.pc / "c.gcode").unlink()
    (rig.pc / "Jess/Old").mkdir()
    (rig.pc / "Jess/a.gcode").rename(rig.pc / "Jess/Old/a.gcode")
    assert rig.g.run(rig.pc)["removed"] == 0          # first look: might be a file being replaced
    assert rig.g.run(rig.pc)["removed"] == 2
    assert rig.remote() == ["Jess/Old/a.gcode", "Jess/b.gcode"]


def test_pull_now_removes_at_once(rig):
    (rig.pc / "c.gcode").unlink()
    assert rig.g.run(rig.pc, now_please=True)["removed"] == 1


def test_moved_file_keeps_old_copy_until_new_one_is_sent(rig):
    (rig.pc / "c.gcode").rename(rig.pc / "d.gcode")
    good = rig.g.upload
    rig.g.upload = lambda *a: (_ for _ in ()).throw(OSError("down"))
    rig.sync(); rig.sync()
    assert "c.gcode" in rig.remote()
    rig.g.upload = good
    rig.sync()
    assert "c.gcode" not in rig.remote() and "d.gcode" in rig.remote()


def test_moved_folder_leaves_no_empty_folder(rig):
    (rig.pc / "Jess").rename(rig.pc / "Jessica")
    rig.sync()
    assert rig.remote() == ["Jessica/a.gcode", "Jessica/b.gcode", "c.gcode"]
    assert not (rig.printer.root / "Jess").exists()


def test_folder_with_server_only_file_stays(rig):
    (rig.printer.root / "Jess/server.gcode").write_bytes(b"x")
    (rig.printer.root / "only.gcode").write_bytes(b"x")
    shutil.rmtree(rig.pc / "Jess")
    rig.sync()
    assert rig.remote() == ["Jess/server.gcode", "c.gcode", "only.gcode"]


def test_missing_empty_or_unreadable_folder_deletes_nothing(rig, monkeypatch):
    before = rig.remote()
    rig.pc.rename(rig.tmp / "away")
    rig.sync()
    rig.pc.mkdir()                                     # there, but empty (drive not ready)
    rig.sync(); rig.sync()
    assert rig.remote() == before
    rig.pc.rmdir(); (rig.tmp / "away").rename(rig.pc)  # back: nothing held any more
    rig.sync()
    assert rig.m.HELD_KEY not in rig.g.state
    (rig.pc / "c.gcode").unlink()
    real = os.walk

    def walk(top, onerror=None):
        onerror(PermissionError("no"))
        return real(top)
    monkeypatch.setattr(rig.m.os, "walk", walk)
    rig.sync(); rig.sync()
    assert rig.remote() == before


def test_mass_delete_is_held_even_later_then_asked(rig):
    rig.put(*[f"bulk/{i}.gcode" for i in range(8)])
    rig.sync()
    shutil.rmtree(rig.pc / "bulk")
    rig.sync(); rig.sync()
    rig.put(*[f"new{i}.gcode" for i in range(9)])      # more files now than were lost: still held
    rig.start(); rig.sync(); rig.sync()
    assert sum(p.startswith("bulk/") for p in rig.remote()) == 8
    s = rig.g.run(rig.pc, now_please=True)
    assert len(s["gone"]) == 8 and s["removed"] == 0
    for p in s["gone"]:
        rig.files.delete(p, False)                     # "yes" in the Files tab
    assert rig.g.run(rig.pc, now_please=True)["gone"] == [] and rig.m.HELD_KEY not in rig.g.state


def test_first_run_after_update(rig):
    """State from the old helper: moved files are cleaned up, deleted ones only after asking."""
    (rig.pc / "Old").mkdir()
    shutil.copy2(rig.pc / "c.gcode", rig.pc / "Old/c.gcode")
    rig.sync()
    (rig.pc / "c.gcode").unlink()
    (rig.pc / "Jess/a.gcode").unlink()
    del rig.g.state[rig.m.ROOT_KEY]
    rig.g.state_file.write_text(rig.m.json.dumps(rig.g.state))
    rig.start(); rig.sync(); rig.sync()
    assert rig.remote() == ["Jess/a.gcode", "Jess/b.gcode", "Old/c.gcode"]
    assert rig.g.run(rig.pc, now_please=True)["gone"] == ["Jess/a.gcode"]


def test_other_folder_set_deletes_nothing(rig):
    before = rig.remote()
    other = rig.tmp / "other"
    other.mkdir()
    (other / "z.gcode").write_bytes(b"z"); os.utime(other / "z.gcode", (rig.t, rig.t))
    for _ in range(3):
        rig.g.run(other)
    assert rig.remote() == sorted(before + ["z.gcode"])


def test_different_file_offline_and_printing(rig):
    (rig.printer.root / "c.gcode").write_bytes(b"someone else's file")
    (rig.pc / "c.gcode").unlink()
    rig.sync()
    assert "c.gcode" in rig.remote()                   # not the copy this PC sent
    (rig.pc / "Jess/a.gcode").unlink()
    rig.offline = True
    rig.sync(); rig.sync()
    assert "Jess/a.gcode" in rig.remote() and "Jess/a.gcode" in rig.g.state
    rig.offline = False
    real = rig.g.delete
    rig.g.delete = lambda p, d: (_ for _ in ()).throw(OSError("409 that file is printing"))
    assert rig.g.run(rig.pc)["failed"] == 1
    rig.g.delete = real
    assert rig.g.run(rig.pc)["removed"] == 1


def test_archived_file_is_deleted_too(rig):
    rig.files.trim(1)
    gone = [r for r in ("Jess/a.gcode", "Jess/b.gcode", "c.gcode") if rig.files.archived(r)][0]
    (rig.pc / gone).unlink()
    rig.sync()
    assert not rig.files.archived(gone)


def test_pull_done_passes_removed_and_gone(client):
    r = client.post("/api/files/pull/done", json={"request": 1, "removed": 2, "gone": ["a.gcode"]}).json()
    assert r["result"]["removed"] == 2 and r["result"]["gone"] == ["a.gcode"]
