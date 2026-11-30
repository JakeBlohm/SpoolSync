"""tools/cfs_watch.py: logs CFS slot changes (printer side and SpoolSync side)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

from spoolsync import inventory

spec = importlib.util.spec_from_file_location("cfs_watch", Path(__file__).parent.parent / "tools" / "cfs_watch.py")
cfs_watch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cfs_watch)


def state(colour="#0333333", rfid="", type_="PLA"):
    # INVENTED FIXTURE - replace with real data (shape per creality_link.cfs_materials)
    mats = [{"id": i, "vendor": "Generic", "type": "PLA", "color": "#0ffffff", "name": "Generic PLA",
             "rfid": "", "state": 1, "percent": 100, "selected": 0} for i in range(4)]
    mats[1].update(color=colour, rfid=rfid, type=type_, name="Hyper PLA" if rfid else "Generic PLA")
    return {"feedState": 0, "state": 0, "boxsInfo": {"materialBoxs": [
        {"id": 0, "type": 1, "materials": [{"id": 0}]},
        {"id": 1, "type": 0, "materials": mats}]}}


def test_swap_to_tagged_spool_is_logged(conn):
    before = {"printer": cfs_watch.printer_view(state()), "ours": {}, "sync": {}}
    after = {"printer": cfs_watch.printer_view(state("#0cc0000", "101001")), "ours": {},
             "sync": {"2": {"spool_id": 7, "ok": True, "message": ""}}}
    lines = cfs_watch.diff_lines(before, after, conn)
    assert any(l.startswith("slot 1B PRINTER:") and "#CC0000" in l and "rfid='101001'" in l for l in lines)
    assert any("material code 101001 = " in l for l in lines)
    assert any(l.startswith("slot 1B SPOOLSYNC WROTE") for l in lines)
    assert not any(l.startswith("slot 1A") for l in lines)


def test_spoolsync_view_reads_slot_assignments(conn):
    preset = inventory.list_presets(conn)[0]
    spool = inventory.create_spool(conn, preset_id=preset["id"], colour_hex="#333333")
    with conn:
        conn.execute("INSERT OR REPLACE INTO slots (printer_id, slot_no, spool_id) VALUES (1, 2, ?)", (spool["id"],))
    view = cfs_watch.spoolsync_view(conn)
    assert view[2]["id"] == spool["id"] and view[2]["colour_hex"] == "#333333"
    assert "(empty)" == cfs_watch.describe_ours(view.get(3))


def test_other_k2_fields_are_logged():
    """feedState stays 0 for CFS loads (Jake, 30 Nov): log any other K2 value that changes."""
    import importlib.util, pathlib
    path = pathlib.Path(__file__).resolve().parent.parent / "tools" / "cfs_watch.py"
    spec = importlib.util.spec_from_file_location("cfs_watch_k2", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    # INVENTED FIXTURE - replace with real data (field names made up to test the diff)
    a = {"feedState": 0, "nozzleTemp": "200", "cfsState": 0,
         "boxsInfo": {"materialBoxs": [{"id": 1, "type": 0, "state": 0, "temp": 30, "materials": []}]}}
    b = {"feedState": 0, "nozzleTemp": "210", "cfsState": 3,
         "boxsInfo": {"materialBoxs": [{"id": 1, "type": 0, "state": 2, "temp": 31, "materials": []}]}}
    prev = {"k2": mod.k2_scalars(a)}
    cur = {"k2": mod.k2_scalars(b)}
    lines = mod.diff_lines(prev, cur, None)
    assert "k2 cfsState = 3" in lines and "k2 box1.state = 2" in lines
    assert not any("Temp" in l or "temp" in l for l in lines)
