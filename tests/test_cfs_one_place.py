"""A spool lives in one place only: the CFS counts as a place like a storage slot.

Auto-detect (the printer reads a SpoolSync tag), a pick on the dashboard, a drag on the Storage
page and Move all take the spool out of its old place, and the spool it replaces swaps into
the place the new one came from - also when the old one was taken out first.
"""
from __future__ import annotations

from spoolsync import api, db, inventory, storage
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


def _spool(conn, colour):
    preset = inventory.list_presets(conn)[0]
    return inventory.create_spool(conn, preset["id"], colour_hex=colour, remaining_g=900)["id"]


def _tagged(slot_no, spool_id, colour):
    # INVENTED FIXTURE - replace with real data: a SpoolSync-written tag (serial = spool number)
    raw = f"{spool_id:040d}"
    return SlotReading(slot_no=slot_no, present=True, material_code="", colour_hex=colour,
                       serial=str(spool_id), raw_tag=raw)


def _empty(slot_no):
    return SlotReading(slot_no=slot_no, present=False, material_code="", colour_hex="")


def _watcher(conn, readings):
    snap = PrinterSnapshot(connected=True, state="standby", slots=readings)
    bus = EventBus()
    return Watcher(OneSnap(snap), conn, bus, UsageEngine(conn, bus)), snap


def _places(conn):
    cfs = {r["slot_no"]: r["spool_id"] for r in conn.execute("SELECT slot_no, spool_id FROM slots WHERE slot_no > 0")}
    store = {r["id"]: r["spool_id"] for r in conn.execute("SELECT id, spool_id FROM storage_slots")}
    return cfs, store


def _containers(conn, n=4):
    return [s["id"] for s in storage.create_group(conn, "Containers", n, "container")["slots"]]


def _where(conn, spool_id):
    """Every place a spool is in (must be at most one)."""
    out = [f"cfs{r[0]}" for r in conn.execute(
        "SELECT slot_no FROM slots WHERE slot_no BETWEEN 1 AND 16 AND spool_id = ?", (spool_id,))]
    out += [f"storage{r[0]}" for r in conn.execute("SELECT id FROM storage_slots WHERE spool_id = ?", (spool_id,))]
    return out


def test_auto_detect_takes_spool_out_of_storage_and_swaps_after_the_old_was_taken_out(conn):
    """Jake's case: 1D held spool A; A was pulled out, then Black PETG (in Containers 4) went in
    and the printer read its tag. PETG must leave Containers 4 and A must go there."""
    box = _containers(conn)
    a, petg = _spool(conn, "#FF8000"), _spool(conn, "#101010")
    storage.move_spool(conn, petg, box[3])
    w, snap = _watcher(conn, [_tagged(4, a, "#FF8000")])
    w.tick()
    assert _where(conn, a) == ["cfs4"]

    snap.slots = [_empty(4)]          # A taken out
    w.tick()
    assert _where(conn, a) == []      # unplaced for now
    snap.slots = [_tagged(4, petg, "#101010")]   # PETG goes in, the printer reads it
    w.tick()
    assert _where(conn, petg) == ["cfs4"]
    assert _where(conn, a) == [f"storage{box[3]}"]


def test_auto_detect_straight_swap(conn):
    box = _containers(conn)
    a, b = _spool(conn, "#FF8000"), _spool(conn, "#101010")
    storage.move_spool(conn, b, box[1])
    w, snap = _watcher(conn, [_tagged(1, a, "#FF8000")])
    w.tick()
    snap.slots = [_tagged(1, b, "#101010")]   # changed between two polls
    w.tick()
    assert _where(conn, b) == ["cfs1"] and _where(conn, a) == [f"storage{box[1]}"]


def test_taken_out_spool_that_was_put_away_is_not_moved(conn):
    box = _containers(conn)
    a, b = _spool(conn, "#FF8000"), _spool(conn, "#101010")
    storage.move_spool(conn, b, box[0])
    w, snap = _watcher(conn, [_tagged(2, a, "#FF8000")])
    w.tick()
    snap.slots = [_empty(2)]
    w.tick()
    storage.move_spool(conn, a, box[2])       # Jake put A away himself
    snap.slots = [_tagged(2, b, "#101010")]
    w.tick()
    assert _where(conn, a) == [f"storage{box[2]}"]
    assert _where(conn, b) == ["cfs2"]
    assert _places(conn)[1][box[0]] is None


def test_set_by_hand_swaps_with_storage(conn):
    box = _containers(conn)
    a, b = _spool(conn, "#FF8000"), _spool(conn, "#101010")
    api._assign_slot(conn, 3, a)
    storage.move_spool(conn, b, box[2])
    api._assign_slot(conn, 3, b)              # dashboard pick or drag from Containers 3
    assert _where(conn, b) == ["cfs3"] and _where(conn, a) == [f"storage{box[2]}"]


def test_cfs_to_cfs_swaps(conn):
    a, b = _spool(conn, "#FF8000"), _spool(conn, "#101010")
    api._assign_slot(conn, 1, a)
    api._assign_slot(conn, 2, b)
    api._assign_slot(conn, 2, a)              # drag 1A onto 1B
    assert _where(conn, a) == ["cfs2"] and _where(conn, b) == ["cfs1"]


def test_remove_then_set_by_hand_swaps(conn):
    box = _containers(conn)
    a, b = _spool(conn, "#FF8000"), _spool(conn, "#101010")
    api._assign_slot(conn, 5, a)
    storage.move_spool(conn, b, box[0])
    api._assign_slot(conn, 5, None)           # dragged to Unplaced / Remove
    api._assign_slot(conn, 5, b)
    assert _where(conn, a) == [f"storage{box[0]}"] and _where(conn, b) == ["cfs5"]


def test_move_to_cfs_and_back(conn):
    box = _containers(conn)
    a, b = _spool(conn, "#FF8000"), _spool(conn, "#101010")
    api._assign_slot(conn, 4, a)
    storage.move_spool(conn, b, box[1])
    r = storage.move_spool(conn, b, None, cfs_slot=4)     # Move to: CFS 1D
    assert r["swapped"]["id"] == a
    assert _where(conn, b) == ["cfs4"] and _where(conn, a) == [f"storage{box[1]}"]
    # and dragging the CFS spool onto a taken storage slot swaps the other way
    storage.move_spool(conn, b, box[1])
    assert _where(conn, b) == [f"storage{box[1]}"] and _where(conn, a) == ["cfs4"]
    assert storage.place_of(conn, a)["slot_no"] == 4


def test_move_api_and_storage_list_offer_the_cfs(client):
    preset = client.get("/api/presets").json()[0]
    sid = client.post("/api/spools", json={"preset_id": preset["id"], "colour_hex": "#101010",
                                            "remaining_g": 900}).json()["id"]
    r = client.post(f"/api/spools/{sid}/move", json={"cfs_slot": 2})
    assert r.status_code == 200, r.text
    assert r.json()["spool"]["place"]["kind"] == "cfs"
    cfs = client.get("/api/storage").json()["cfs"]
    assert [c["spool"]["id"] for c in cfs if c["slot_no"] == 2] == [sid]
    assert client.post(f"/api/spools/{sid}/move", json={"cfs_slot": 17}).status_code == 400


def test_existing_duplicate_is_cleaned_up(tmp_path):
    path = tmp_path / "d.db"
    conn = db.connect(path)
    from spoolsync.presets_seed import seed_presets
    seed_presets(conn)
    box = _containers(conn)
    petg = _spool(conn, "#101010")
    # how 3 Dec looked: #119 in CFS 1D (found by the printer) and still in Containers 4
    conn.execute("UPDATE storage_slots SET spool_id = ? WHERE id = ?", (petg, box[3]))
    conn.execute("INSERT INTO slots (printer_id, slot_no, spool_id, present, tag_seen) VALUES (1, 4, ?, 1, 'x')", (petg,))
    conn.commit()
    conn.close()
    conn = db.connect(path)        # startup repairs it
    assert _where(conn, petg) == ["cfs4"]
    conn.close()


def test_picked_spool_kept_when_cfs_sync_shows_it_and_match_is_ambiguous(conn):
    # INVENTED FIXTURE - replace with real data: an untagged spool, then the K2 showing the colour
    # SpoolSync's CFS sync wrote for the picked spool
    a = _spool(conn, "#101010")
    _spool(conn, "#101010")       # a second spool of the same colour: match by colour is ambiguous
    w, snap = _watcher(conn, [SlotReading(slot_no=6, present=True, material_code="", colour_hex="#FFFFFF")])
    w.tick()
    api._assign_slot(conn, 6, a)
    snap.slots = [SlotReading(slot_no=6, present=True, material_code="", colour_hex="#101010")]
    w.tick()
    assert _where(conn, a) == ["cfs6"]
