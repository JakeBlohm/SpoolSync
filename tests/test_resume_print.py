"""Update during a print: SpoolSync restarts and must carry on tracking the running print."""
from __future__ import annotations

from spoolsync import inventory
from spoolsync.events import EventBus
from spoolsync.printer.adapter import PrinterSnapshot
from spoolsync.usage import UsageEngine
from spoolsync.watcher import Watcher


class Seq:
    def __init__(self, snaps):
        self.snaps = list(snaps)

    def get_snapshot(self):
        return self.snaps.pop(0) if len(self.snaps) > 1 else self.snaps[0]

    def fetch_gcode(self, filename):
        return "; filament used [g] = 100"


def _loaded_spool(conn):
    preset = inventory.list_presets(conn)[0]
    sp = inventory.create_spool(conn, preset["id"], remaining_g=1000)
    conn.execute("UPDATE slots SET spool_id = ? WHERE printer_id = 1 AND slot_no = 0", (sp["id"],))
    conn.commit()
    return sp


def _snap(state, p):
    return PrinterSnapshot(connected=True, state=state, filename="box.gcode", progress=p)


def test_restart_mid_print_charges_the_whole_print(conn):
    sp = _loaded_spool(conn)
    bus = EventBus()
    w = Watcher(Seq([_snap("printing", 0.0), _snap("printing", 0.4)]), conn, bus, UsageEngine(conn, bus))
    w.tick(); w.tick()
    # restart: a new engine and watcher, same database
    w2 = Watcher(Seq([_snap("printing", 0.5), _snap("complete", 1.0)]), conn, bus, UsageEngine(conn, bus))
    w2.tick()
    assert w2.engine.active is not None and w2.engine.active["start_progress"] == 0.0
    w2.tick()
    assert inventory.get_spool(conn, sp["id"])["remaining_g"] == 900.0
    assert conn.execute("SELECT COUNT(*) FROM prints").fetchone()[0] == 1


def test_print_ended_during_restart_is_still_charged(conn):
    sp = _loaded_spool(conn)
    bus = EventBus()
    w = Watcher(Seq([_snap("printing", 0.0)]), conn, bus, UsageEngine(conn, bus))
    w.tick()
    w2 = Watcher(Seq([_snap("complete", 1.0)]), conn, bus, UsageEngine(conn, bus))
    w2.tick()
    assert inventory.get_spool(conn, sp["id"])["remaining_g"] == 900.0
    assert w2.engine.active is None


def test_update_allowed_while_printing(client):
    r = client.post("/api/system/update")
    assert r.status_code != 409


def test_restart_from_a_version_without_saved_state(conn):
    """The first update: the old version left an open print row with no saved state."""
    sp = _loaded_spool(conn)
    from datetime import datetime
    conn.execute("INSERT INTO prints (printer_id, filename, state, progress, usage_known, estimated, started_at)"
                 " VALUES (1, 'box.gcode', 'printing', 0.3, 1, 0, ?)", (datetime.now().isoformat(timespec="seconds"),))
    conn.commit()
    bus = EventBus()
    w = Watcher(Seq([_snap("printing", 0.4), _snap("complete", 1.0)]), conn, bus, UsageEngine(conn, bus))
    w.tick(); w.tick()
    assert inventory.get_spool(conn, sp["id"])["remaining_g"] == 900.0
    assert conn.execute("SELECT COUNT(*) FROM prints").fetchone()[0] == 1


def test_more_filaments_than_slots_map_to_matching_cfs_spool(conn):
    """7 filaments, one CFS: filaments 5-7 go to the CFS spool that fits, never to 2A-2C."""
    from spoolsync.usage import map_filaments

    presets = inventory.list_presets(conn)
    pla = next(p for p in presets if p["material"] == "PLA")
    colours = ["#FFFFFF", "#AAAAAA", "#555555", "#000000"]
    for n, hex_ in enumerate(colours, start=1):
        sp = inventory.create_spool(conn, pla["id"], colour_hex=hex_, remaining_g=500)
        conn.execute("INSERT OR REPLACE INTO slots (printer_id, slot_no, spool_id, present) VALUES (1, ?, ?, 1)",
                     (n, sp["id"]))
    conn.commit()
    m = map_filaments(conn, 7, ["PLA"] * 7, colours + ["#F0F0F0", "#101010", "#5A5A5A"])
    assert [m[i] for i in range(4)] == [1, 2, 3, 4]
    assert m[4] == 1 and m[5] == 4 and m[6] == 3


def test_confirm_spools_for_a_multi_colour_print(conn):
    presets = inventory.list_presets(conn)
    pla = next(p for p in presets if p["material"] == "PLA")
    a = inventory.create_spool(conn, pla["id"], colour_hex="#FFFFFF", remaining_g=500)
    b = inventory.create_spool(conn, pla["id"], colour_hex="#000000", remaining_g=500)
    c = inventory.create_spool(conn, pla["id"], colour_hex="#010101", remaining_g=500)
    for n, sp in ((1, a), (2, b)):
        conn.execute("INSERT OR REPLACE INTO slots (printer_id, slot_no, spool_id, present) VALUES (1, ?, ?, 1)",
                     (n, sp["id"]))
    conn.commit()
    bus = EventBus()
    eng = UsageEngine(conn, bus)
    gcode = "; filament used [g] = 10, 20\n; filament_colour = #FFFFFF;#000000\n; filament_type = PLA;PLA\n"
    eng.start("duo.gcode", gcode, {1: a["id"], 2: b["id"]}, 0.0)
    info = eng.spool_choices()
    assert [(f["label"], f["colour"], f["spool_id"]) for f in info["filaments"]] == \
        [("1A", "#FFFFFF", a["id"]), ("1B", "#000000", b["id"])]
    assert info["confirmed"] is False
    eng.confirm_spools({2: c["id"]})  # it was really the other black roll
    assert eng.spool_choices()["confirmed"] is True
    eng.finish("complete", 1.0)
    assert inventory.get_spool(conn, c["id"])["remaining_g"] == 480.0
    assert inventory.get_spool(conn, b["id"])["remaining_g"] == 500.0


def test_print_spools_endpoint_without_a_print(client):
    assert client.get("/api/print/spools").json() == {"filaments": []}
    assert client.post("/api/print/spools", json={"slots": {"1": None}}).status_code == 409
