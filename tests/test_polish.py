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


def test_catalog_search_and_preset(client):
    st = client.get("/api/catalog/status").json()
    assert st["count"] > 1000 and "Sunlu" in st["brand_list"]
    hits = client.get("/api/catalog/search?q=sunlu matte petg black").json()
    row = hits[0]
    assert row["brand"] == "Sunlu" and row["material"] == "PETG" and row["finish"] == "matte"
    assert row["colour_hex"].startswith("#") and row["spool_weight_g"]
    out = client.post(f"/api/catalog/{row['id']}/preset").json()
    assert out["created"] and out["preset"]["name"] == row["preset_name"]
    assert out["preset"]["spool_weight_g"] == row["spool_weight_g"]
    assert out["preset"]["nozzle_temp"] == row["nozzle_temp"]
    assert out["preset"]["cfs_material_code"] == ""  # automatic
    assert out["preset"]["cfs"] == {"material_code": "100003", "vendor_code": "0000",
                                    "name": "Generic PETG", "auto": True}
    assert out["preset"]["cfs_verified"] is False
    again = client.post(f"/api/catalog/{row['id']}/preset").json()
    assert not again["created"] and again["preset"]["id"] == out["preset"]["id"]
    assert client.post("/api/catalog/999999/preset").status_code == 404


def test_catalog_finish_and_refresh(tmp_path):
    import gzip, io, json, tarfile
    from spoolsync.catalog import Catalog, build_rows, finish_of, preset_name

    docs = [{"manufacturer": "Acme", "filaments": [
        {"name": "Silk {color_name}", "material": "PLA", "density": 1.24, "diameters": [1.75],
         "weights": [{"weight": 1000, "spool_weight": 150}], "extruder_temp_range": [200, 220],
         "colors": [{"name": "Gold", "hex": "c9a227"}, {"name": "Duo", "hexes": ["ff0000", "0000ff"],
                                                         "multi_color_direction": "coaxial"}]},
        {"name": "{color_name}", "material": "PETG", "density": 1.27, "diameters": [2.85],
         "weights": [{"weight": 1000}], "colors": [{"name": "Red", "hex": "ff0000"}]}]}]
    rows = build_rows(docs)
    assert len(rows) == 2  # 2.85 mm skipped
    assert rows[0]["e"] == 210 and finish_of(rows[0]) == "silk" and finish_of(rows[1]) == "silk"
    from spoolsync.catalog import style_of
    assert rows[1]["md"] == "c" and style_of(rows[1]) == "dual" and style_of(rows[0]) == ""
    assert style_of({"l": "", "c": "Sunset", "h": ["ff0000", "ffff00", "0000ff"], "md": "l"}) == "gradient"
    assert style_of({"l": "Rainbow", "c": "Mix", "h": ["ff0000"]}) == "multi"
    assert style_of({"l": "", "c": "Duo", "h": ["ff0000", "0000ff"]}) == "dual"   # no direction: 2 = two-tone
    assert preset_name(rows[0]) == "Acme Silk PLA"

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        many = {"manufacturer": "Acme", "filaments": [dict(docs[0]["filaments"][0], colors=[
            {"name": f"C{i}", "hex": "123456"} for i in range(150)])]}
        data = json.dumps(many).encode()
        info = tarfile.TarInfo("SpoolmanDB-main/filaments/acme.json")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    cat = Catalog(tmp_path)
    assert cat.status()["file"] == "bundled"
    st = cat.refresh(fetch=lambda url: buf.getvalue())
    assert st["count"] == 150 and st["file"] == "downloaded" and cat.brands() == ["Acme"]


def test_storage_rule_covers_material_variants(conn):
    from spoolsync import storage
    assert storage.material_in("TPU-95A", ["TPU"]) and storage.material_in("petg-cf", ["PETG"])
    assert not storage.material_in("PLA+", ["PLA"]) and not storage.material_in("PLAX", ["PLA"])


def test_catalog_synonyms():
    from spoolsync.catalog import Catalog
    hits = Catalog().search("sunlu matte black rapid petg")
    assert hits and hits[0]["colour_hex"] == "#151616"
    assert len(Catalog().search("gray petg", limit=999)) == len(Catalog().search("grey petg", limit=999))


def test_preset_colours_database_and_user(client):
    # a preset named the owner's way links itself to the right database line
    p = client.post("/api/presets", json={"name": "Sunlu Matte Rapid PETG", "brand": "Sunlu",
                                          "material": "PETG"}).json()
    out = client.get(f"/api/presets/{p['id']}/colours").json()
    assert out["catalog_key"] == "Sunlu|High Speed Matte|PETG" and out["linked_automatically"]
    names = {c["name"]: c["hex"] for c in out["colours"]}
    assert names["Black"] == "#151616" and len(names) >= 10
    # user colour, tagged user, reused; same name updates instead of duplicating
    c = client.post(f"/api/presets/{p['id']}/colours", json={"name": "Jess Green", "hex": "#b8f5a0"}).json()
    assert c["source"] == "user" and c["hex"] == "#B8F5A0"
    client.post(f"/api/presets/{p['id']}/colours", json={"name": "jess green", "hex": "#00ff00"})
    user = client.get(f"/api/presets/{p['id']}/colours").json()["user"]
    assert len(user) == 1 and user[0]["hex"] == "#00FF00"
    assert client.post(f"/api/presets/{p['id']}/colours", json={"name": "", "hex": "#00ff00"}).status_code == 400
    assert client.delete(f"/api/presets/{p['id']}/colours/{user[0]['id']}").status_code == 204
    # an unclear name stays unlinked; it can be linked by hand via PATCH catalog_key
    q = client.post("/api/presets", json={"name": "Mystery", "brand": "Nobody", "material": "PLA"}).json()
    assert client.get(f"/api/presets/{q['id']}/colours").json()["colours"] == []
    lines = client.get("/api/catalog/lines?q=sunlu silk").json()
    assert lines and all(l["brand"] == "Sunlu" for l in lines)
    client.patch(f"/api/presets/{q['id']}", json={"catalog_key": lines[0]["key"]})
    assert client.get(f"/api/presets/{q['id']}/colours").json()["colours"]
