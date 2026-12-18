"""Orca filament profiles, the PC sync script, the export check and the installer."""
import importlib.util
import json
from pathlib import Path

from spoolsync import orca

_SYNC = Path(__file__).resolve().parent.parent / "orca" / "spoolsync-orca-sync.py"
_spec = importlib.util.spec_from_file_location("orca_sync", _SYNC)
sync = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sync)


def _setup(client):
    p = client.post("/api/presets", json={"name": "Sunlu Matte Rapid PETG", "brand": "Sunlu", "material": "PETG",
                                          "nozzle_temp": 240, "bed_temp": 75, "spool_weight_g": 189,
                                          "density_g_cm3": 1.27}).json()
    for _ in range(4):
        client.post("/api/spools", json={"preset_id": p["id"], "colour_hex": "#151616", "colour_name": "Black"})
    white = client.post("/api/spools", json={"preset_id": p["id"], "colour_hex": "#EEEEEE",
                                             "colour_name": "White"}).json()
    return p, white


def test_profiles_one_per_stock_group_plus_loaded(client):
    p, white = _setup(client)
    client.patch(f"/api/presets/{p['id']}", json={"orca": {"flow_ratio": 0.97, "pressure_advance": 0.035,
                                                           "max_volumetric_speed": 20, "first_layer_nozzle": 245}})
    data = client.get("/api/orca/profiles").json()
    names = [x["name"] for x in data["profiles"] if "Sunlu" in x["name"]]
    assert names == ["SS - PETG Black Matte Rapid · Sunlu", "SS - PETG White Matte Rapid · Sunlu"]
    black = next(x for x in data["profiles"] if x["name"].startswith("SS - PETG Black Matte"))["json"]
    assert black["inherits"] == "" and black["from"] == "User"          # standalone (root) preset
    assert "Generic PETG @K2-all" in black["filament_notes"][0]
    assert black["filament_id"] == orca.filament_id(black["name"]) and black["filament_id"].startswith("P")
    assert black["filament_max_volumetric_speed"] and black["filament_start_gcode"]  # base settings copied in
    assert black["filament_type"] == ["PETG"] and black["default_filament_colour"] == ["#151616"]
    assert black["nozzle_temperature"] == ["240"] and black["nozzle_temperature_initial_layer"] == ["245"]
    assert black["hot_plate_temp"] == ["75"] and black["filament_flow_ratio"] == ["0.97"]
    assert black["pressure_advance"] == ["0.035"] and black["enable_pressure_advance"] == ["1"]
    assert black["filament_max_volumetric_speed"] == ["20"] and black["filament_settings_id"] == [black["name"]]
    assert "4 spool(s)" in black["filament_notes"][0]
    assert not any(x["name"] in ("SS - Loaded spool", "SS - CFS 1A") for x in data["profiles"])

    v1 = data["version"]
    client.patch(f"/api/presets/{p['id']}", json={"orca": {"flow_ratio": 0.95}})
    assert client.get("/api/orca/profiles").json()["version"] != v1
    z = client.get("/api/orca/profiles.zip")
    assert z.status_code == 200 and z.content[:2] == b"PK"


def test_bad_tuning_rejected_and_inherits_override(client):
    p, _ = _setup(client)
    assert client.patch(f"/api/presets/{p['id']}", json={"orca": {"flow_ratio": "lots"}}).status_code == 400
    out = client.patch(f"/api/presets/{p['id']}", json={"orca": {"inherits": "Generic PETG-CF @K2-all"}}).json()
    assert out["orca"] == {"inherits": "Generic PETG-CF @K2-all"}
    prof = next(x for x in client.get("/api/orca/profiles").json()["profiles"]
                if x["name"] == "SS - PETG Black Matte Rapid · Sunlu")
    assert prof["json"]["inherits"] == "" and "Generic PETG-CF @K2-all" in prof["json"]["filament_notes"][0]
    assert "base_id = \n" in prof["info"]


def test_default_bases():
    assert orca.default_base("PLA", "silk") == "Generic PLA-Silk @K2-all"
    assert orca.default_base("PLA", "", "Sunlu High Speed PLA") == "Generic PLA High Speed @Creality K2-all"
    assert orca.default_base("TPU-95A") == "Generic TPU @K2-all"
    assert orca.default_base("PLA+") == "Generic PLA @K2-all"
    assert all(b in orca.BASES for b in [orca.default_base(m) for m in ("PLA", "PETG", "ABS", "ASA", "TPU", "PA", "PETG-CF")])


def test_sync_writes_updates_and_removes_only_its_own(tmp_path):
    root = tmp_path / "OrcaSlicer"
    mine = root / "user" / "default" / "filament"
    mine.mkdir(parents=True)
    (mine / "My PLA.json").write_text("{}")
    (mine / "SS - Old.json").write_text("{}")
    (mine / "SS - Old.info").write_text("")
    data = {"version": "a", "profiles": [{"file": "SS - X.json", "json": {"name": "SS - X"}, "info": "i"}]}
    assert sync.apply(data, sync.filament_dirs(root)) == {"written": 1, "removed": 1, "unchanged": 0}
    assert sorted(p.name for p in mine.iterdir()) == ["My PLA.json", "SS - X.info", "SS - X.json"]
    assert sync.apply(data, sync.filament_dirs(root))["unchanged"] == 1


def test_sync_against_server(client, tmp_path, monkeypatch):
    _setup(client)
    monkeypatch.setattr(sync, "fetch", lambda server, token: client.get("/api/orca/profiles").json())
    monkeypatch.setattr(sync, "log_path", lambda: tmp_path / "log.txt")
    assert sync.main(["--server", "http://x", "--orca-dir", str(tmp_path / "Orca"), "--once"]) == 0
    files = sorted(p.name for p in (tmp_path / "Orca" / "user" / "default" / "filament").glob("*.json"))
    assert "SS - PETG Black Matte Rapid · Sunlu.json" in files


def _no_cfs(client):
    import sqlite3
    c = sqlite3.connect(client.app.state.db_path)
    c.execute("UPDATE slots SET present = 0, spool_id = NULL WHERE slot_no > 0")
    c.commit()
    c.close()


def test_check_warns_on_material_colour_and_grams(client):
    _no_cfs(client)
    p, white = _setup(client)
    client.post(f"/api/spools/{white['id']}/load", json={"loaded_on_printer": True})
    ok = client.post("/api/check", json={"grams": [50], "types": ["PETG"], "colours": ["#F0F0F0"]}).json()
    assert ok["ok"] and ok["warnings"] == []
    bad = client.post("/api/check", json={"grams": [50], "types": ["PLA"], "colours": ["#151616"]}).json()
    assert not bad["ok"]
    assert bad["warnings"][0].startswith("Wrong material") and "Different colour" in bad["warnings"][1]
    short = client.post("/api/check", json={"grams": [5000], "types": ["PETG"]}).json()
    assert not short["ok"] and short["warnings"][0].startswith("Not enough filament")
    # PLA+ spool vs a PLA slice is fine
    pp = client.post("/api/presets", json={"name": "eSUN PLA+", "brand": "eSUN", "material": "PLA+"}).json()
    s = client.post("/api/spools", json={"preset_id": pp["id"], "colour_hex": "#FFFFFF"}).json()
    client.post(f"/api/spools/{s['id']}/load", json={"loaded_on_printer": True})
    assert client.post("/api/check", json={"grams": [10], "types": ["PLA"], "colours": ["#FFFFFF"]}).json()["ok"]


def test_installer_served_with_server_address(client):
    r = client.get("/orca-tools/install.ps1")
    assert r.status_code == 200 and '$Server = "http://testserver"' in r.text and "__SERVER__" not in r.text
    assert "def main" in client.get("/orca-tools/spoolsync-check.py").text
    assert "def apply" in client.get("/orca-tools/spoolsync-orca-sync.py").text
    assert client.get("/orca-tools/secret.txt").status_code == 404



def test_no_fixed_slot_profiles(client):
    p, white = _setup(client)
    client.put("/api/slots/2", json={"spool_id": white["id"]})
    names = [x["name"] for x in client.get("/api/orca/profiles").json()["profiles"]]
    assert not any(n.startswith(("SS - CFS", "SS - Loaded")) for n in names)
    # the slot's lane still points at the spool's own profile
    lane = orca.lane_data(_conn(client))["lane2"]
    assert lane["name"] == "SS - PETG White Matte Rapid · Sunlu"


def test_lane_data_points_at_exact_profiles(client):
    _no_cfs(client)
    p, white = _setup(client)
    lanes = orca.lane_data(_conn(client))
    assert lanes == {"lane1": {"lane": "0", "material": "", "color": "", "filament_id": ""}}  # nothing loaded
    client.post(f"/api/spools/{white['id']}/load", json={"loaded_on_printer": True})
    lane = orca.lane_data(_conn(client))["lane1"]
    assert lane["material"] == "PETG" and lane["color"] == "#EEEEEE" and lane["spool_id"] == white["id"]
    assert lane["name"] == "SS - PETG White Matte Rapid · Sunlu"
    assert lane["filament_id"] == orca.filament_id(lane["name"]) and lane["nozzle_temp"] == 240
    # the profile with that id exists in what the PC sync writes
    ids = {x["json"]["filament_id"] for x in client.get("/api/orca/profiles").json()["profiles"]}
    assert lane["filament_id"] in ids


def test_lane_data_with_cfs(client):
    p, white = _setup(client)
    client.put("/api/slots/3", json={"spool_id": white["id"]})
    lanes = orca.lane_data(_conn(client))
    assert sorted(lanes) == ["lane1", "lane2", "lane3", "lane4"]
    assert lanes["lane3"]["lane"] == "2" and lanes["lane3"]["color"] == "#EEEEEE"
    assert lanes["lane1"]["material"] == ""


def test_proxy_answers_lane_data_and_forwards_the_rest():
    import json as _json
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from spoolsync.orca_proxy import make_router

    seen = []

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path)
            body = _json.dumps({"result": {"namespace": "fluidd", "value": {}}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        app = FastAPI()
        app.include_router(make_router(f"http://127.0.0.1:{server.server_address[1]}",
                                       lane_provider=lambda: {"lane1": {"lane": "0", "material": "PLA"}}))
        c = TestClient(app)
        r = c.get("/server/database/item?namespace=lane_data").json()
        assert r["result"]["value"]["lane1"]["material"] == "PLA" and not seen
        assert c.get("/server/database/item?namespace=lane_data&key=lane1").json()["result"]["value"]["lane"] == "0"
        assert c.get("/server/database/item?namespace=lane_data&key=lane9").status_code == 404
        assert c.get("/server/database/item?namespace=fluidd").json()["result"]["namespace"] == "fluidd"
        assert seen == ["/server/database/item?namespace=fluidd"]
    finally:
        server.shutdown()


def _conn(client):
    from spoolsync import db
    return db.connect(client.app.state.db_path)


def test_sync_keeps_cloud_id_and_marks_update(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("orcasync", _SYNC)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    d = tmp_path / "user" / "acct" / "filament"; d.mkdir(parents=True)
    # what Orca's cloud sync left behind: old inheriting preset with a cloud id
    (d / "SS - X.json").write_text('{"name": "SS - X", "inherits": "Generic PLA @K2-all"}')
    (d / "SS - X.info").write_text("sync_info = \nuser_id = 7ce8\nsetting_id = abc-123\nbase_id = VVc\nupdated_time = 1\n")
    data = {"profiles": [{"file": "SS - X.json", "json": {"name": "SS - X", "inherits": "", "filament_id": "P1234567"},
                          "info": "sync_info = create\nuser_id = \nsetting_id = \nbase_id = \nupdated_time = 5\n"}]}
    assert m.apply(data, [d])["written"] == 1
    info = m.read_info(d / "SS - X.info")
    assert info["sync_info"] == "update" and info["setting_id"] == "abc-123" and info["user_id"] == "7ce8"
    assert info["base_id"] == "" and int(info["updated_time"]) > 1
    assert m.apply(data, [d])["written"] == 0  # unchanged afterwards


def _sync_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("orcasync2", _SYNC)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


def test_gcode_folder_sync(tmp_path):
    import os, time as _t
    m = _sync_module()
    root = tmp_path / "K2"; (root / "Jess").mkdir(parents=True)
    old = _t.time() - 60
    for rel, data in {"cube.gcode": b"abc", "Jess/cat.gcode": b"meow!", "notes.txt": b"x", "Jess/on.gcode": b"12"}.items():
        (root / rel).write_bytes(data); os.utime(root / rel, (old, old))
    sent = []
    g = m.GcodeSync("http://s", None, tmp_path / "state.json",
                    uploader=lambda folder, f: sent.append((folder, f.name)),
                    lister=lambda folder: {"on.gcode": 2} if folder == "Jess" else {})
    assert g.run(root)["uploaded"] == 0          # first look: wait until files stop changing
    s = g.run(root)
    assert sorted(sent) == [("", "cube.gcode"), ("Jess", "cat.gcode")] and s["already_there"] == 1
    assert g.run(root)["uploaded"] == 0          # nothing new
    (root / "cube.gcode").write_bytes(b"changed"); os.utime(root / "cube.gcode", (old + 5, old + 5))
    g.run(root); g.run(root)
    assert sent[-1] == ("", "cube.gcode")
    # a fresh process remembers what was sent
    g2 = m.GcodeSync("http://s", None, tmp_path / "state.json", uploader=lambda *a: sent.append(a), lister=lambda f: {})
    n = len(sent); g2.run(root); g2.run(root)
    assert len(sent) == n


def test_upload_gcode_multipart(tmp_path, monkeypatch):
    m = _sync_module()
    f = tmp_path / "a b.gcode"; f.write_bytes(b"G28\n")
    seen = {}

    class R:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def read(self): return b"{}"

    def fake(req, timeout):
        seen["body"] = req.data; seen["ct"] = req.headers["Content-type"]; seen["url"] = req.full_url
        return R()
    monkeypatch.setattr(m.urllib.request, "urlopen", fake)
    m.upload_gcode("http://s:8000", None, "Jess", f)
    assert seen["url"] == "http://s:8000/api/files/upload" and "boundary=" in seen["ct"]
    assert b'name="path"\r\n\r\nJess' in seen["body"] and b'filename="a b.gcode"' in seen["body"] and b"G28" in seen["body"]


def test_helper_version_matches_served_bytes(client):
    import hashlib
    v = client.get("/orca-tools/version").json()["latest"]
    body = client.get("/orca-tools/spoolsync-orca-sync.py").content
    assert v == hashlib.sha256(body).hexdigest()[:8] == hashlib.sha256(_SYNC.read_bytes()).hexdigest()[:8]


def test_sync_removes_profiles_under_the_old_name(tmp_path):
    m = _sync_module()
    d = tmp_path / "filament"; d.mkdir()
    (d / "SpoolSync - CFS 1A.json").write_text("{}")
    (d / "SpoolSync - CFS 1A.info").write_text("")
    (d / "My own PLA.json").write_text("{}")
    data = {"prefix": "SS - ", "profiles": [{"file": "SS - CFS 1A.json", "json": {"name": "SS - CFS 1A"}, "info": ""}]}
    st = m.apply(data, [d])
    assert st["written"] == 1 and st["removed"] == 1
    assert sorted(p.name for p in d.glob("*.json")) == ["My own PLA.json", "SS - CFS 1A.json"]


def test_export_check_line_works_on_any_pc(client, tmp_path):
    """Orca's cloud syncs the post-processing line to every PC (Jake's work laptop failed every
    export on the old fixed Python path): the line only names Windows' cmd.exe and a .cmd that
    the helper writes on each PC; without it the line exits 0."""
    ps1 = client.get("/orca-tools/install.ps1").text
    line = [l for l in ps1.splitlines() if l.strip().startswith("$Check = ")][0]
    assert "C:\\Windows\\System32\\cmd.exe" in line and "(exit 0) else" in line
    assert "python" not in line.lower() and "--server" not in line
    assert sync.write_check_cmd("http://s:8000", "tok", folder=tmp_path, exe=str(tmp_path / "python.exe"))
    text = (tmp_path / "spoolsync-check.cmd").read_text()
    assert f'if not exist "{tmp_path / "python.exe"}" exit /b 0' in text
    assert '"%~dp0spoolsync-check.py" --server http://s:8000 --token tok %*' in text
    assert not sync.write_check_cmd("http://s:8000", "tok", folder=tmp_path, exe=str(tmp_path / "python.exe"))


def test_settings_page_line_matches_installer(client):
    import re
    ps1 = client.get("/orca-tools/install.ps1").text
    line = re.search(r"\$Check = '(.+)'", ps1).group(1)
    page = client.get("/settings.html").text
    assert line in page.replace("&quot;", '"')


def _ranges(client):
    data = client.get("/api/orca/profiles").json()
    return {x["name"]: x["json"] for x in data["profiles"]}


def _compatible(a, b):
    """Orca's Print::check_multi_filaments_compatibility: each nozzle temp inside the other's range."""
    ta, tb = int(a["nozzle_temperature"][0]), int(b["nozzle_temperature"][0])
    return (int(b["nozzle_temperature_range_low"][0]) <= ta <= int(b["nozzle_temperature_range_high"][0])
            and int(a["nozzle_temperature_range_low"][0]) <= tb <= int(a["nozzle_temperature_range_high"][0]))


def test_pla_and_petg_slice_together(client):
    pla = client.post("/api/presets", json={"name": "Flow PLA", "brand": "Flow", "material": "PLA",
                                            "nozzle_temp": 200, "bed_temp": 60}).json()
    petg = client.post("/api/presets", json={"name": "Flow PETG", "brand": "Flow", "material": "PETG",
                                             "nozzle_temp": 250, "bed_temp": 75}).json()
    for p in (pla, petg):
        client.post("/api/spools", json={"preset_id": p["id"], "colour_hex": "#111111", "colour_name": "Black"})
    profs = _ranges(client)
    a, b = profs["SS - PLA Black · Flow"], profs["SS - PETG Black · Flow"]
    assert a["nozzle_temperature"] == ["200"] and b["nozzle_temperature"] == ["250"]  # print temps untouched
    assert _compatible(a, b)
    assert all(_compatible(x, y) for x in profs.values() for y in profs.values())
    for x in profs.values():  # still a valid range (Orca: low < high)
        assert int(x["nozzle_temperature_range_low"][0]) < int(x["nozzle_temperature_range_high"][0])

    # Settings -> OrcaSlicer: turned off, each profile keeps its own +-20 range again
    assert client.put("/api/settings", json={"orca": {"mix_temps": False}}).json()["saved"]
    assert client.get("/api/settings").json()["orca"]["mix_temps"] is False
    profs = _ranges(client)
    a, b = profs["SS - PLA Black · Flow"], profs["SS - PETG Black · Flow"]
    assert a["nozzle_temperature_range_low"] == ["180"] and a["nozzle_temperature_range_high"] == ["220"]
    assert not _compatible(a, b)
