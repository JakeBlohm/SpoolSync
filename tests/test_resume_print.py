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


def _cfs(conn, colours, names=None):
    presets = inventory.list_presets(conn)
    pla = next(p for p in presets if p["material"] == "PLA")
    ids = []
    for n, hex_ in enumerate(colours, start=1):
        sp = inventory.create_spool(conn, pla["id"], colour_hex=hex_, remaining_g=500,
                                    colour_name=(names or {}).get(n, ""))
        conn.execute("INSERT OR REPLACE INTO slots (printer_id, slot_no, spool_id, present) VALUES (1, ?, ?, 1)",
                     (n, sp["id"]))
        ids.append(sp["id"])
    conn.commit()
    return ids


def test_slice_colours_go_to_where_they_are_in_the_cfs(conn):
    """Sliced with white as filament 3, but white is in 1B: it prints from 1B (Jake, 29 Nov)."""
    from spoolsync.usage import map_filaments

    _cfs(conn, ["#000000", "#FFFFFF", "#E53935", "#1E88E5"])
    m = map_filaments(conn, 3, ["PLA"] * 3, ["#1E88E5", "#E53935", "#FFFFFF"])
    assert m == {0: 4, 1: 3, 2: 2}


def test_profile_name_beats_colour(conn):
    from spoolsync.orca import build
    from spoolsync.usage import map_filaments

    ids = _cfs(conn, ["#FFFFFF", "#FEFEFE"], names={1: "Snow", 2: "Ivory"})
    ivory = build(conn)["spool_profile"][ids[1]]
    # colour alone is closest to 1A, but the slice used the Ivory profile
    m = map_filaments(conn, 1, ["PLA"], ["#FFFFFF"], names=[ivory])
    assert m == {0: 2}


def test_same_colour_twice_shares_the_slot_and_unmatched_take_free_slots(conn):
    from spoolsync.usage import map_filaments

    _cfs(conn, ["#FFFFFF", "#000000"])
    m = map_filaments(conn, 3, ["PLA"] * 3, ["#FFFFFF", "#FFFFFF", "#00FF00"])
    assert m[0] == 1 and m[1] == 1 and m[2] == 2


def test_gcode_names_are_read():
    from spoolsync.gcode import parse_gcode_usage

    u = parse_gcode_usage('; filament_settings_id = "SS - White PLA · Sunlu";"SS - Black PLA · Sunlu"\n')
    assert u["names"] == ["SS - White PLA · Sunlu", "SS - Black PLA · Sunlu"]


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


def test_history_keeps_what_the_k2_measured_next_to_the_charge(conn):
    """Jake: doesn't the K2 report usage? Klipper's filament_used (all colours) is kept per print
    next to what SpoolSync charged and the purge estimate, to check one against the other."""
    from spoolsync.api import _list_prints

    ids = _cfs(conn, ["#FFFFFF", "#000000"])
    eng = UsageEngine(conn, EventBus())
    gcode = ("; filament used [g] = 10, 20\n; filament_colour = #FFFFFF;#000000\n; filament_type = PLA;PLA\n"
             "; flush_volumes_matrix = 0,100,100,0\n; filament_density = 1.24;1.24\n"
             "; purge_in_prime_tower = 0\n; total filament change = 4\n")
    eng.start("duo.gcode", gcode, {1: ids[0], 2: ids[1]}, 0.0)
    eng.finish("complete", 1.0, printer_used_mm=10500.0)
    row = _list_prints(conn)[0]
    assert row["purge_g"] == 0.5                       # 2 loads each x 100 mm³ x 1.24
    assert row["charged_g"] == 30.5
    assert row["printer_used_g"] == round(10500 * 3.14159265 * 0.875 ** 2 / 1000 * 1.24, 1)


def test_dashboard_shows_usage_live_during_the_print(client):
    """Jake: can the usage update live? /api/slots takes off what the running print has used
    so far (the spool itself is charged at the end)."""
    conn = client.app.state.engine.conn
    ids = _cfs(conn, ["#FFFFFF", "#000000"])
    eng = client.app.state.engine
    eng.start("duo.gcode", "; filament used [g] = 10, 40\n; filament_colour = #FFFFFF;#000000\n"
              "; filament_type = PLA;PLA\n", {1: ids[0], 2: ids[1]}, 0.0)
    eng.update_progress(0.25)
    assert eng.live_usage() == {ids[0]: 2.5, ids[1]: 10.0}
    slots = {s["slot_no"]: s for s in client.get("/api/slots").json()}
    assert slots[2]["spool"]["used_this_print_g"] == 10.0
    assert slots[2]["spool"]["remaining_g"] == 490.0
    assert inventory.get_spool(conn, ids[1])["remaining_g"] == 500.0   # not charged yet
