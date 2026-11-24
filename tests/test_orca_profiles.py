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
    assert names == ["SpoolSync - Sunlu Matte Rapid PETG Black", "SpoolSync - Sunlu Matte Rapid PETG White"]
    black = next(x for x in data["profiles"] if x["name"].endswith("PETG Black"))["json"]
    assert black["inherits"] == "Generic PETG @K2-all" and black["from"] == "User"
    assert black["filament_type"] == ["PETG"] and black["default_filament_colour"] == ["#151616"]
    assert black["nozzle_temperature"] == ["240"] and black["nozzle_temperature_initial_layer"] == ["245"]
    assert black["hot_plate_temp"] == ["75"] and black["filament_flow_ratio"] == ["0.97"]
    assert black["pressure_advance"] == ["0.035"] and black["enable_pressure_advance"] == ["1"]
    assert black["filament_max_volumetric_speed"] == ["20"] and black["filament_settings_id"] == [black["name"]]
    assert "4 spool(s)" in black["filament_notes"][0]
    loaded = next(x for x in data["profiles"] if x["name"] == "SpoolSync - Loaded spool")["json"]
    assert loaded["default_filament_colour"] == ["#808080"] and "empty" in loaded["filament_notes"][0]

    v1 = data["version"]
    client.post(f"/api/spools/{white['id']}/load", json={"loaded_on_printer": True})
    data = client.get("/api/orca/profiles").json()
    assert data["profiles"][0]["name"] == "SpoolSync - Loaded spool"
    assert data["profiles"][0]["json"]["default_filament_colour"] == ["#EEEEEE"]
    assert data["version"] != v1
    z = client.get("/api/orca/profiles.zip")
    assert z.status_code == 200 and z.content[:2] == b"PK"


def test_bad_tuning_rejected_and_inherits_override(client):
    p, _ = _setup(client)
    assert client.patch(f"/api/presets/{p['id']}", json={"orca": {"flow_ratio": "lots"}}).status_code == 400
    out = client.patch(f"/api/presets/{p['id']}", json={"orca": {"inherits": "Generic PETG-CF @K2-all"}}).json()
    assert out["orca"] == {"inherits": "Generic PETG-CF @K2-all"}
    prof = next(x for x in client.get("/api/orca/profiles").json()["profiles"]
                if x["name"] == "SpoolSync - Sunlu Matte Rapid PETG Black")
    assert prof["json"]["inherits"] == "Generic PETG-CF @K2-all" and "base_id = LrzCY2ZsMGzQ9hZW" in prof["info"]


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
    (mine / "SpoolSync - Old.json").write_text("{}")
    (mine / "SpoolSync - Old.info").write_text("")
    data = {"version": "a", "profiles": [{"file": "SpoolSync - X.json", "json": {"name": "SpoolSync - X"}, "info": "i"}]}
    assert sync.apply(data, sync.filament_dirs(root)) == {"written": 1, "removed": 1, "unchanged": 0}
    assert sorted(p.name for p in mine.iterdir()) == ["My PLA.json", "SpoolSync - X.info", "SpoolSync - X.json"]
    assert sync.apply(data, sync.filament_dirs(root))["unchanged"] == 1


def test_sync_against_server(client, tmp_path, monkeypatch):
    _setup(client)
    monkeypatch.setattr(sync, "fetch", lambda server, token: client.get("/api/orca/profiles").json())
    monkeypatch.setattr(sync, "log_path", lambda: tmp_path / "log.txt")
    assert sync.main(["--server", "http://x", "--orca-dir", str(tmp_path / "Orca"), "--once"]) == 0
    files = sorted(p.name for p in (tmp_path / "Orca" / "user" / "default" / "filament").glob("*.json"))
    assert "SpoolSync - Sunlu Matte Rapid PETG Black.json" in files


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



def test_cfs_slot_profiles_follow_slots_and_never_disappear(client):
    p, white = _setup(client)
    names = lambda: [x["name"] for x in client.get("/api/orca/profiles").json()["profiles"]]
    first = names()[:5]
    # the fake printer has one CFS unit -> 1A..1D always listed, right after Loaded spool
    assert first == ["SpoolSync - Loaded spool", "SpoolSync - CFS 1A", "SpoolSync - CFS 1B",
                     "SpoolSync - CFS 1C", "SpoolSync - CFS 1D"]
    client.put("/api/slots/2", json={"spool_id": white["id"]})
    prof = {x["name"]: x["json"] for x in client.get("/api/orca/profiles").json()["profiles"]}
    b = prof["SpoolSync - CFS 1B"]
    assert b["default_filament_colour"] == ["#EEEEEE"] and b["inherits"] == "Generic PETG @K2-all"
    assert f"#{white['id']}" in b["filament_notes"][0]
    client.put("/api/slots/2", json={"spool_id": None})
    prof = {x["name"]: x["json"] for x in client.get("/api/orca/profiles").json()["profiles"]}
    assert prof["SpoolSync - CFS 1B"]["default_filament_colour"] == ["#808080"]   # still there, empty


def test_no_cfs_no_slot_profiles(client):
    _no_cfs(client)
    import sqlite3
    c = sqlite3.connect(client.app.state.db_path)
    c.execute("UPDATE slots SET present = 0, spool_id = NULL WHERE slot_no > 0")
    c.commit()
    c.close()
    names = [x["name"] for x in client.get("/api/orca/profiles").json()["profiles"]]
    assert names[0] == "SpoolSync - Loaded spool" and not any("CFS" in n for n in names)
