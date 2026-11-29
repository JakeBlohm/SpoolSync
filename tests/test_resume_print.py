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
