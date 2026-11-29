"""Files tab uploads: replace a same-name file, catch damaged uploads, Pull now."""
from __future__ import annotations

import hashlib
import io
import json

import httpx
import pytest

from spoolsync.files import FilesError, MoonrakerFiles


def _printer(saved_as=None, size_on_printer=None):
    """INVENTED FIXTURE - replace with real data: a Moonraker that may save under another name."""
    seen = []

    def handler(request: httpx.Request):
        seen.append((request.method, request.url.path, request.content))
        if request.url.path == "/server/files/upload":
            return httpx.Response(201, json={"result": {"item": {"path": saved_as or "Jess/box.gcode", "root": "gcodes"},
                                                        "action": "create_file"}})
        if request.url.path == "/server/files/metadata":
            return httpx.Response(200, json={"result": {"size": size_on_printer if size_on_printer is not None else 9}})
        return httpx.Response(200, json={"result": "ok"})

    return MoonrakerFiles("http://k2:7125", httpx.Client(transport=httpx.MockTransport(handler))), seen


def test_upload_sends_checksum():
    f, seen = _printer()
    body = b"G28\nG1 X1"
    assert f.upload("Jess", "box.gcode", io.BytesIO(body))["path"] == "Jess/box.gcode"
    up = [s for s in seen if s[1] == "/server/files/upload"][0][2]
    assert hashlib.sha256(body).hexdigest().encode() in up and body in up


def test_upload_saved_under_other_name_replaces_old():
    f, seen = _printer(saved_as="Jess/box(1).gcode")
    f.upload("Jess", "box.gcode", io.BytesIO(b"G28\nG1 X1"))
    calls = [(m, p) for m, p, _ in seen]
    assert ("DELETE", "/server/files/gcodes/Jess/box.gcode") in calls
    move = [c for m, p, c in seen if p == "/server/files/move"][0]
    assert json.loads(move) == {"source": "gcodes/Jess/box(1).gcode", "dest": "gcodes/Jess/box.gcode"}


def test_upload_deletes_the_old_file_first():
    """Overwriting in place left the K2 screen listing both copies - delete, then upload."""
    f, seen = _printer()
    f.upload("Jess", "box.gcode", io.BytesIO(b"G28\nG1 X1"))
    calls = [(m, p) for m, p, _ in seen]
    assert calls.index(("DELETE", "/server/files/gcodes/Jess/box.gcode")) < \
        calls.index(("POST", "/server/files/upload"))


def test_upload_of_a_new_file_deletes_nothing():
    state = {"there": False}

    def handler(request: httpx.Request):
        if request.url.path == "/server/files/metadata":
            if not state["there"]:
                return httpx.Response(404, json={"error": {"message": "no file"}})
            return httpx.Response(200, json={"result": {"size": 9}})
        if request.url.path == "/server/files/upload":
            state["there"] = True
            return httpx.Response(201, json={"result": {"item": {"path": "box.gcode"}}})
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    f = MoonrakerFiles("http://k2:7125", httpx.Client(transport=httpx.MockTransport(handler)))
    assert f.upload("", "box.gcode", io.BytesIO(b"G28\nG1 X1"))["path"] == "box.gcode"


def test_replacing_the_printing_file_fails_instead_of_duplicating():
    def handler(request: httpx.Request):
        if request.url.path == "/server/files/metadata":
            return httpx.Response(200, json={"result": {"size": 9}})
        if request.method == "DELETE":
            return httpx.Response(403, json={"error": {"message": "File currently in use"}})
        raise AssertionError("must not upload")

    f = MoonrakerFiles("http://k2:7125", httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(FilesError) as e:
        f.upload("", "box.gcode", io.BytesIO(b"G28\nG1 X1"))
    assert "can't replace box.gcode" in str(e.value)


def test_upload_size_mismatch_is_an_error():
    f, _ = _printer(size_on_printer=3)
    with pytest.raises(FilesError) as e:
        f.upload("", "box.gcode", io.BytesIO(b"G28\nG1 X1"))
    assert "3 bytes" in str(e.value)


def test_thumb_cached_only_when_versioned(client):
    # the demo/local backend has no thumbnails: just check the 404 path doesn't break with v
    assert client.get("/api/files/thumb", params={"path": "x.gcode", "v": "1-2"}).status_code in (404, 400)


def test_pull_now_round_trip(client):
    st = client.get("/api/files/pull").json()
    assert st["helper_online"] is False and st["request"] == 0
    assert client.get("/api/files/pull", params={"helper": 1}).json()["helper_online"] is True
    req = client.post("/api/files/pull").json()["request"]
    assert req == 1
    done = client.post("/api/files/pull/done", json={"request": req, "uploaded": 2}).json()
    assert done["done"] == 1 and done["result"]["uploaded"] == 2


def test_helper_pull_now(tmp_path, monkeypatch):
    import os
    import time as _t

    from tests.test_orca_profiles import _sync_module

    m = _sync_module()
    root = tmp_path / "K2"
    root.mkdir()
    f = root / "cube.gcode"
    f.write_bytes(b"G28\n")
    old = _t.time() - 10
    os.utime(f, (old, old))
    sent = []
    g = m.GcodeSync("http://s", None, tmp_path / "state.json", uploader=lambda *a: sent.append(a),
                    lister=lambda folder: {})
    # a normal loop waits one more loop before sending; Pull now sends at once
    assert g.run(root)["uploaded"] == 0
    g2 = m.GcodeSync("http://s", None, tmp_path / "state2.json", uploader=lambda *a: sent.append(a),
                     lister=lambda folder: {})
    assert g2.run(root, now_please=True)["uploaded"] == 1

    # the helper only pulls when the request number went up
    posted = []
    state = {"request": 0}
    monkeypatch.setattr(m, "_get_json", lambda s, t, p: dict(state))
    monkeypatch.setattr(m, "_post_json", lambda s, t, p, b: posted.append(b) or {})
    monkeypatch.setattr(m, "load_json", lambda p: {"gcode_folder": str(root)})
    pulled = m.pull_if_asked("http://s", None, g2, None)
    assert pulled == 0 and not posted
    state["request"] = 1
    assert m.pull_if_asked("http://s", None, g2, pulled) == 1
    assert posted and posted[0]["request"] == 1


def test_helper_resends_same_size_newer_file(tmp_path):
    from tests.test_orca_profiles import _sync_module

    m = _sync_module()
    root = tmp_path / "K2"
    root.mkdir()
    f = root / "cube.gcode"
    f.write_bytes(b"G28\n")
    sent = []
    st = f.stat()
    # same size on the printer but older than the PC's file: a re-slice - send it
    g = m.GcodeSync("http://s", None, tmp_path / "s.json", uploader=lambda *a: sent.append(a),
                    lister=lambda folder: {"cube.gcode": {"size": st.st_size, "modified": st.st_mtime - 100}})
    import os, time as _t
    old = _t.time() - 10
    os.utime(f, (old, old))
    g.list_remote = lambda folder: {"cube.gcode": {"size": 4, "modified": old - 100}}
    assert g.run(root, now_please=True)["uploaded"] == 1
    g3 = m.GcodeSync("http://s", None, tmp_path / "s3.json", uploader=lambda *a: sent.append(a),
                     lister=lambda folder: {"cube.gcode": {"size": 4, "modified": old + 5}})
    assert g3.run(root, now_please=True)["already_there"] == 1


def test_helper_pull_now_resends_a_file_deleted_on_the_printer(tmp_path):
    import os
    import time as _t

    from tests.test_orca_profiles import _sync_module

    m = _sync_module()
    root = tmp_path / "K2"
    (root / "Dad").mkdir(parents=True)
    f = root / "Dad" / "Back_FIX.gcode"
    f.write_bytes(b"G28\n")
    old = _t.time() - 10
    os.utime(f, (old, old))
    sent = []
    remote = {"Dad": {}}
    g = m.GcodeSync("http://s", None, tmp_path / "s.json", uploader=lambda *a: sent.append(a),
                    lister=lambda folder: remote[folder])
    assert g.run(root, now_please=True)["uploaded"] == 1
    remote["Dad"] = {"Back_FIX.gcode": {"size": 4, "modified": old}}
    assert g.run(root, now_please=True)["uploaded"] == 0          # still there: nothing to do
    assert g.run(root)["uploaded"] == 0                           # normal loops never list
    remote["Dad"] = {}                                            # deleted on the K2's screen
    assert g.run(root)["uploaded"] == 0                           # one-way: a normal loop leaves it
    assert g.run(root, now_please=True)["uploaded"] == 1          # Pull now puts it back
    assert len(sent) == 2 and sent[-1][0] == "Dad"

    def broken(folder):
        raise OSError("SpoolSync down")
    g.list_remote = broken
    assert g.run(root, now_please=True)["uploaded"] == 0          # can't tell: don't resend
