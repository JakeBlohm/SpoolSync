"""Spool clone/delete/restore, finishes, full preset edit/delete, the Files tab, job info."""
import httpx
import pytest

from spoolsync import inventory
from spoolsync.api import _job_info
from spoolsync.files import FilesError, LocalFiles, MoonrakerFiles, clean_path
from spoolsync.printer.adapter import PrinterSnapshot


def test_finish_guessed_from_preset_and_overridable(client):
    preset = client.post("/api/presets", json={"name": "Generic PLA Matt", "brand": "Generic",
                                               "material": "PLA", "net_weight_g": 1000}).json()
    spool = client.post("/api/spools", json={"preset_id": preset["id"]}).json()
    assert spool["finish"] == "matte" and not spool["finish_custom"]
    spool = client.patch(f"/api/spools/{spool['id']}", json={"finish": "silk"}).json()
    assert spool["finish"] == "silk" and spool["finish_custom"]
    assert client.patch(f"/api/spools/{spool['id']}", json={"finish": "glittery"}).status_code == 400


def test_guess_finish_words():
    assert inventory.guess_finish("Sunlu Silk PLA") == "silk"
    assert inventory.guess_finish("PETG", "Translucent Blue") == "transparent"
    assert inventory.guess_finish("Hyper PLA-CF") == "carbon"
    assert inventory.guess_finish("Sunlu PLA", "Black") == ""


def test_clone_into_storage(client):
    spool = client.post("/api/spools", json={"preset_id": 1, "colour_hex": "#123456",
                                             "colour_name": "Navy", "remaining_g": 200}).json()
    client.post(f"/api/spools/{spool['id']}/weigh", json={"gross_g": 400, "empty_spool_g": 180})
    slot = client.post("/api/storage/slots", json={"name": "Box"}).json()
    clone = client.post(f"/api/spools/{spool['id']}/clone", json={"slot_id": slot["id"]})
    assert clone.status_code == 201
    c = clone.json()
    assert c["id"] != spool["id"]
    assert c["colour_hex"] == "#123456" and c["colour_name"] == "Navy"
    assert c["remaining_g"] == 1000.0           # a fresh full spool
    assert c["empty_spool_g"] == 180.0           # remembered empty weight copied
    assert c["place"]["slot_id"] == slot["id"]
    assert client.post("/api/spools/9999/clone").status_code == 404


def test_archive_restore_and_permanent_delete(client):
    spool = client.post("/api/spools", json={"preset_id": 1}).json()
    sid = spool["id"]
    slot = client.post("/api/storage/slots", json={"name": "Shelf"}).json()
    client.post(f"/api/spools/{sid}/move", json={"slot_id": slot["id"]})
    assert client.delete(f"/api/spools/{sid}").json()["archived"]
    assert client.patch(f"/api/spools/{sid}", json={"archived": 0}).json()["archived"] is False
    assert client.delete(f"/api/spools/{sid}?permanent=1").json() == {"deleted": sid}
    assert client.get(f"/api/spools/{sid}").status_code == 404
    storage = client.get("/api/storage").json()
    assert storage["standalone"][0]["spool"] is None


def test_preset_full_edit_and_delete(client):
    p = client.post("/api/presets", json={"name": "Test PETG", "brand": "T", "material": "PETG",
                                          "net_weight_g": 1000, "spool_weight_g": 200}).json()
    out = client.patch(f"/api/presets/{p['id']}", json={
        "name": "Test PETG HF", "nozzle_temp": 245, "spool_weight_g": 150,
        "colour_hex": "#00FF00", "cfs_material_code": "", "moisture_rate": 0.2}).json()
    assert out["name"] == "Test PETG HF" and out["nozzle_temp"] == 245 and out["spool_weight_g"] == 150
    assert client.patch(f"/api/presets/{p['id']}", json={"name": ""}).status_code == 400
    assert client.patch(f"/api/presets/{p['id']}", json={"bogus": 1}).status_code == 400
    listed = {x["id"]: x for x in client.get("/api/presets").json()}
    assert listed[p["id"]]["spool_count"] == 0

    spool = client.post("/api/spools", json={"preset_id": p["id"]}).json()
    r = client.delete(f"/api/presets/{p['id']}")
    assert r.status_code == 409 and "1 spool" in r.json()["detail"]
    client.delete(f"/api/spools/{spool['id']}?permanent=1")
    assert client.delete(f"/api/presets/{p['id']}").status_code == 204
    assert client.delete(f"/api/presets/{p['id']}").status_code == 404


def test_clean_path_refuses_escape():
    assert clean_path("/Jess//Utility/") == "Jess/Utility"
    for bad in ("../etc", "a/../../b", "~root"):
        with pytest.raises(FilesError):
            clean_path(bad)


def test_local_files_roundtrip(tmp_path):
    import io

    f = LocalFiles(tmp_path / "g")
    f.mkdir("Jess")
    f.upload("Jess", "box.gcode", io.BytesIO(b"G28\n"))
    listing = f.list("Jess")
    assert [x["name"] for x in listing["files"]] == ["box.gcode"]
    f.move("Jess/box.gcode", "Archive/box2.gcode")
    assert f.list("Archive")["files"][0]["name"] == "box2.gcode"
    f.print("Archive/box2.gcode")
    assert f.printed == ["Archive/box2.gcode"]
    f.delete("Archive", True)
    assert [d["name"] for d in f.list("")["dirs"]] == ["Jess"]


def test_files_api(client):
    r = client.post("/api/files/folder", json={"path": "Jess"})
    assert r.status_code == 201
    up = client.post("/api/files/upload", data={"path": "Jess"},
                     files=[("file", ("a.gcode", b"G28\n")), ("file", ("b.gcode", b"G1\n"))])
    assert up.status_code == 200 and len(up.json()["uploaded"]) == 2
    listing = client.get("/api/files?path=Jess").json()
    assert sorted(x["name"] for x in listing["files"]) == ["a.gcode", "b.gcode"]
    assert listing["kind"] == "local"
    assert client.get("/api/files/download?path=Jess/a.gcode").content == b"G28\n"
    assert client.post("/api/files/move", json={"source": "Jess/a.gcode", "dest": "a.gcode"}).status_code == 200
    assert client.post("/api/files/print", json={"path": "a.gcode"}).status_code == 200
    assert client.delete("/api/files?path=Jess&dir=1").status_code == 200
    assert client.get("/api/files?path=../x").status_code == 400
    assert client.get("/api/files/thumb?path=a.gcode").status_code == 404


def test_moonraker_files_requests():
    seen = []

    def handler(request: httpx.Request):
        seen.append((request.method, request.url.path, request.url.query.decode(), request.content[:200]))
        if request.url.path == "/server/files/directory" and request.method == "GET":
            return httpx.Response(200, json={"result": {
                "dirs": [{"dirname": "Jess", "modified": 1}, {"dirname": ".thumbs"}],
                "files": [{"filename": "box.gcode", "size": 10, "modified": 5,
                           "estimated_time": 3600, "thumbnails": [{"relative_path": ".thumbs/box.png"}]}]}})
        if request.url.path == "/server/files/metadata":
            return httpx.Response(200, json={"result": {"thumbnails": [
                {"width": 32, "height": 32, "relative_path": ".thumbs/s.png"},
                {"width": 300, "height": 300, "relative_path": ".thumbs/l.png"}]}})
        if request.url.path.endswith(".png"):
            return httpx.Response(200, content=b"PNG", headers={"content-type": "image/png"})
        if request.url.path == "/server/files/gcodes/missing.gcode":
            return httpx.Response(404, json={"error": {"message": "File does not exist"}})
        return httpx.Response(200, json={"result": "ok"})

    f = MoonrakerFiles("http://k2:7125", httpx.Client(transport=httpx.MockTransport(handler)))
    listing = f.list("")
    assert [d["name"] for d in listing["dirs"]] == ["Jess"]
    assert listing["files"][0]["has_thumbnail"] and listing["files"][0]["estimated_time"] == 3600
    assert f.thumbnail("Jess/box.gcode") == (b"PNG", "image/png")
    assert seen[-1][1] == "/server/files/gcodes/Jess/.thumbs/l.png"
    f.move("a.gcode", "Jess/a.gcode")
    assert b'"source":"gcodes/a.gcode"' in seen[-1][3].replace(b" ", b"")
    f.delete("Jess", True)
    assert seen[-1][0] == "DELETE" and "force=true" in seen[-1][2]
    f.print("Jess/box.gcode")
    assert seen[-1][1] == "/printer/print/start" and "Jess/box.gcode" in seen[-1][2]
    with pytest.raises(FilesError) as e:
        f.delete("missing.gcode", False)
    assert e.value.status == 404 and "does not exist" in str(e.value)


def test_job_info():
    snap = PrinterSnapshot(connected=True, state="printing", filename="Jess/Utility/Body PLA.gcode",
                           progress=0.25, print_duration=3600, filament_used_mm=12345)
    job = _job_info(snap)
    assert job["name"] == "Body PLA" and job["folder"] == "Jess/Utility"
    assert job["time_left"] == pytest.approx(3 * 3600)
    assert job["filament_used_m"] == 12.35
    assert _job_info(PrinterSnapshot(connected=True, state="standby")) is None


def test_site_files_are_revalidated(client):
    for path in ("/", "/spools.html", "/js/api.js", "/css/style.css"):
        r = client.get(path)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-cache", path
    assert "no-cache" not in client.get("/api/health").headers.get("cache-control", "")


def test_reorder_storage_groups(client):
    a = client.post("/api/storage/groups", json={"name": "Containers", "slots": 2}).json()["id"]
    b = client.post("/api/storage/groups", json={"name": "Cubby", "slotless": True}).json()["id"]
    c = client.post("/api/storage/groups", json={"name": "S4", "slots": 4}).json()["id"]
    names = lambda d: [g["name"] for g in d["groups"]]
    assert names(client.get("/api/storage").json()) == ["Containers", "Cubby", "S4"]  # creation order
    out = client.post("/api/storage/groups/order", json={"ids": [c, a]}).json()
    assert names(out) == ["S4", "Containers", "Cubby"]
    assert names(client.get("/api/storage").json()) == ["S4", "Containers", "Cubby"]
    assert client.post("/api/storage/groups/order", json={"ids": [999]}).status_code == 404
