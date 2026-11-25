import importlib.util
from pathlib import Path

_MODULE_PATH = Path(__file__).resolve().parent.parent / "orca" / "spoolsync-check.py"
_spec = importlib.util.spec_from_file_location("spoolsync_check", _MODULE_PATH)
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)

GCODE = """; filament used [g] = 180.0
; filament_type = PETG
; filament_colour = #151616
; filament_settings_id = "SpoolSync - Sunlu High Speed Matte PETG Black"
"""
SHORT = {"ok": False, "slots": [{"slot_no": 2, "label": "1B", "needed_g": 180, "remaining_g": 120,
                                  "enough": False, "spool_label": "Sunlu PETG Black"}]}


def _gcode(tmp_path, text=GCODE):
    path = tmp_path / "gcode.gcode"
    path.write_text(text, encoding="utf-8")
    return str(path)


def _post(response=None, captured=None, error=False):
    def fake(url, payload, token):
        if captured is not None:
            captured.append((url, payload, token))
        if error:
            raise OSError("refused")
        return response
    return fake


def test_posts_to_api_check_with_material_and_colour(tmp_path):
    captured = []
    assert mod.main([_gcode(tmp_path), "--server", "http://192.168.178.54:8000/", "--token", "t"],
                    post_json=_post({"ok": True, "slots": []}, captured)) == 0
    url, payload, token = captured[0]
    assert url == "http://192.168.178.54:8000/api/check" and token == "t"
    assert payload == {"grams": [180], "types": ["PETG"], "colours": ["#151616"],
                       "names": ["SpoolSync - Sunlu High Speed Matte PETG Black"]}


def test_old_short_response_stops_without_dialog(tmp_path, capsys):
    code = mod.main([_gcode(tmp_path), "--server", "http://x", "--no-dialog"], post_json=_post(SHORT))
    assert code == 1
    assert "Slot 2 (Sunlu PETG Black) has 120 g, print needs 180 g" in capsys.readouterr().err


def test_dialog_yes_continues_no_stops(tmp_path):
    resp = {"ok": False, "warnings": ["Wrong material: sliced for PLA, but X (PETG) is loaded."]}
    seen = []
    ask_yes = lambda title, msg: seen.append(msg) or True
    assert mod.main([_gcode(tmp_path), "--server", "http://x"], post_json=_post(resp), ask=ask_yes) == 0
    assert "Wrong material" in seen[0] and "Continue anyway?" in seen[0]
    assert mod.main([_gcode(tmp_path), "--server", "http://x"], post_json=_post(resp), ask=lambda t, m: False) == 1


def test_warn_only_never_stops(tmp_path, capsys):
    assert mod.main([_gcode(tmp_path), "--server", "http://x", "--warn-only"], post_json=_post(SHORT),
                    ask=lambda t, m: False) == 0
    assert "WARNING" in capsys.readouterr().err


def test_ok_and_unreachable_are_silent(tmp_path, capsys):
    assert mod.main([_gcode(tmp_path), "--server", "http://x"], post_json=_post({"ok": True, "warnings": []})) == 0
    assert mod.main([_gcode(tmp_path), "--server", "http://x"], post_json=_post(error=True)) == 0
    assert capsys.readouterr() == ("", "")


def test_no_usage_never_posts(tmp_path):
    def boom(*a):
        raise AssertionError("should not post")
    assert mod.main([_gcode(tmp_path, "G1 X10\n"), "--server", "http://x"], post_json=boom) == 0


def test_parse_grams():
    assert mod.parse_grams("; filament used [g] = 12.30\n") == [12]
    assert mod.parse_grams("; filament used [g] = 1.4, 22.6\n") == [1, 23]
    assert mod.parse_grams("; total filament weight [g] : 33.3\n") == [33]


def test_check_multi_colour_one_holder(client):
    import sqlite3
    c = sqlite3.connect(client.app.state.db_path)
    c.execute("UPDATE slots SET present = 0, spool_id = NULL WHERE slot_no > 0")
    c.commit(); c.close()
    conn_pid = client.get("/api/presets").json()
    pla = next(p["id"] for p in conn_pid if p["material"] == "PLA")
    b = client.post("/api/spools", json={"preset_id": pla, "colour_hex": "#000000", "remaining_g": 500}).json()
    client.post("/api/spools", json={"preset_id": pla, "colour_hex": "#FFFFFF", "remaining_g": 5}).json()
    client.put("/api/slots/0", json={"spool_id": b["id"]})
    r = client.post("/api/check", json={"grams": [30, 10], "types": ["PLA", "PLA"], "colours": ["#000000", "#FFFFFF"]}).json()
    assert r["manual_swaps"] and not r["ok"]
    assert [e["label"] for e in r["slots"]] == ["Filament 1", "Filament 2"]
    assert any("Not enough filament" in w for w in r["warnings"])
