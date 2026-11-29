"""CFS slots: a spool picked for an unknown slot must survive the next printer poll, leave its
storage place, and the slot suggests likely spools."""
from __future__ import annotations

from spoolsync import api, inventory, storage
from spoolsync.box import SlotReading
from spoolsync.events import EventBus
from spoolsync.printer.adapter import PrinterSnapshot
from spoolsync.usage import UsageEngine
from spoolsync.watcher import Watcher


class OneSnap:
    def __init__(self, snap):
        self.snap = snap

    def get_snapshot(self):
        return self.snap

    def fetch_gcode(self, filename):
        return None


def _spool(conn, colour="#C0C0C0"):
    preset = inventory.list_presets(conn)[0]
    return inventory.create_spool(conn, preset["id"], colour_hex=colour, remaining_g=900)


def test_picked_spool_survives_the_next_poll(conn):
    # INVENTED FIXTURE - replace with real data: a CFS slot with no SpoolSync tag
    reading = SlotReading(slot_no=2, present=True, material_code="99999", colour_hex="#123456",
                          raw_tag="")
    snap = PrinterSnapshot(connected=True, state="standby", slots=[reading])
    bus = EventBus()
    w = Watcher(OneSnap(snap), conn, bus, UsageEngine(conn, bus))
    w.tick()
    assert api._get_slot(conn, 2)["needs_match"] is True

    spool = _spool(conn)
    api._assign_slot(conn, 2, spool["id"])
    w.tick()
    w.tick()
    slot = api._get_slot(conn, 2)
    assert slot["spool"]["id"] == spool["id"] and not slot["needs_match"]
    assert slot["colour_hex"] == "#123456"  # what the printer reported is kept

    # a different spool goes in (the reading changes): it asks again
    snap.slots = [SlotReading(slot_no=2, present=True, material_code="99999", colour_hex="#FF0000")]
    w.tick()
    assert api._get_slot(conn, 2)["needs_match"] is True


def test_assigning_to_cfs_takes_spool_out_of_storage(conn):
    g = storage.create_group(conn, "S4", slots=2)
    spool = _spool(conn)
    storage.move_spool(conn, spool["id"], g["slots"][0]["id"])
    assert storage.place_of(conn, spool["id"])["kind"] == "storage"
    api._assign_slot(conn, 1, spool["id"])
    assert storage.place_of(conn, spool["id"])["kind"] == "cfs"
    # and moving it back to storage takes it out of the CFS slot
    storage.move_spool(conn, spool["id"], g["slots"][1]["id"])
    assert storage.place_of(conn, spool["id"])["kind"] == "storage"
    assert api._get_slot(conn, 1)["spool"] is None


def test_unknown_slot_suggests_nearest_colour(conn):
    near = _spool(conn, "#C1C1C1")
    far = _spool(conn, "#0000FF")
    conn.execute("INSERT INTO slots (printer_id, slot_no, spool_id, present, material_code, colour_hex,"
                 " tag_seen, updated_at) VALUES (1, 3, NULL, 1, '', '#C0C0C0', 'x', '')")
    conn.commit()
    slot = api._get_slot(conn, 3)
    assert slot["needs_match"] and slot["suggestions"][0] == near["id"]
    assert far["id"] not in slot["suggestions"]
