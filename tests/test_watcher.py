from __future__ import annotations

import json
from pathlib import Path

import pytest

from spoolsync import db, inventory, storage
from spoolsync.box import parse_box
from spoolsync.events import EventBus
from spoolsync.printer.adapter import PrinterSnapshot
from spoolsync.presets_seed import seed_presets
from spoolsync.usage import UsageEngine
from spoolsync.watcher import Watcher


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / "test.db")
    db.migrate(connection)
    seed_presets(connection)
    yield connection
    connection.close()


@pytest.fixture
def bus():
    return EventBus()


@pytest.fixture
def engine(conn, bus):
    return UsageEngine(conn, bus, archive_at_g=50)


class FakeAdapter:
    def __init__(self, snapshots, gcode="; filament used [g] = 10"):
        self._snapshots = list(snapshots)
        self._idx = 0
        self._gcode = gcode

    def get_snapshot(self):
        if self._idx < len(self._snapshots):
            snapshot = self._snapshots[self._idx]
            self._idx += 1
            return snapshot
        return self._snapshots[-1]

    def fetch_gcode(self, filename):
        return self._gcode


class RetryFakeAdapter:
    def __init__(self, snapshots, gcodes):
        self._snapshots = list(snapshots)
        self._idx = 0
        self._gcodes = list(gcodes)
        self.fetch_count = 0

    def get_snapshot(self):
        if self._idx < len(self._snapshots):
            snapshot = self._snapshots[self._idx]
            self._idx += 1
            return snapshot
        return self._snapshots[-1]

    def fetch_gcode(self, filename):
        if not self._gcodes:
            return None
        index = min(self.fetch_count, len(self._gcodes) - 1)
        self.fetch_count += 1
        return self._gcodes[index]


def _parsed_box():
    fixture = Path(__file__).resolve().parent / "fixtures" / "box_stock.json"
    with fixture.open() as f:
        raw = json.load(f)
    return parse_box(raw["result"]["status"]["box"])


def _snapshot(state, parsed, progress=0.0, connected=True, filename="test.gcode"):
    return PrinterSnapshot(
        connected=connected,
        state=state,
        filename=filename,
        progress=progress,
        slots=parsed["slots"],
        loaded_slot=parsed["loaded_slot"],
    )


def test_first_tick_fills_slots_and_publishes(conn, bus, engine):
    spool = inventory.create_spool(
        conn,
        6,
        colour_hex="#FFFFFF",
        colour_name="White",
        remaining_g=1000.0,
    )
    conn.commit()

    parsed = _parsed_box()
    adapter = FakeAdapter([_snapshot("standby", parsed)])
    watcher = Watcher(adapter, conn, bus, engine)

    events = []
    bus.subscribe(lambda name, data: events.append((name, data)))

    watcher.tick()

    rows = conn.execute(
        "SELECT slot_no, spool_id, present FROM slots WHERE printer_id = 1 AND slot_no > 0 ORDER BY slot_no"
    ).fetchall()
    assert [tuple(row) for row in rows] == [
        (1, spool["id"], 1),
        (2, None, 1),
        (3, None, 0),
        (4, None, 0),
    ]

    slot_changed = [event for event in events if event[0] == "slot_changed"]
    assert len(slot_changed) == 4
    assert any(
        event[1]["slot_no"] == 1 and event[1]["spool_id"] == spool["id"]
        for event in slot_changed
    )


def test_same_snapshot_again_publishes_nothing_new(conn, bus, engine):
    inventory.create_spool(
        conn,
        6,
        colour_hex="#FFFFFF",
        colour_name="White",
        remaining_g=1000.0,
    )
    conn.commit()

    parsed = _parsed_box()
    adapter = FakeAdapter([_snapshot("standby", parsed)])
    watcher = Watcher(adapter, conn, bus, engine)

    events = []
    bus.subscribe(lambda name, data: events.append((name, data)))

    watcher.tick()
    events.clear()
    watcher.tick()

    assert [event for event in events if event[0] == "slot_changed"] == []


def test_standby_printing_complete_deducts_usage(conn, bus, engine):
    spool = inventory.create_spool(
        conn,
        6,
        colour_hex="#FFFFFF",
        colour_name="White",
        remaining_g=1000.0,
    )
    conn.commit()

    parsed = _parsed_box()
    adapter = FakeAdapter(
        [
            _snapshot("standby", parsed, progress=0.0),
            _snapshot("printing", parsed, progress=0.0),
            _snapshot("complete", parsed, progress=1.0),
        ],
        gcode="; filament used [g] = 10",
    )
    watcher = Watcher(adapter, conn, bus, engine)

    watcher.tick()
    watcher.tick()
    assert engine.active is not None
    watcher.tick()

    assert engine.active is None
    assert inventory.get_spool(conn, spool["id"])["remaining_g"] == 990.0


def test_printing_then_standby_is_cancelled(conn, bus, engine):
    inventory.create_spool(
        conn,
        6,
        colour_hex="#FFFFFF",
        colour_name="White",
        remaining_g=1000.0,
    )
    conn.commit()

    parsed = _parsed_box()
    adapter = FakeAdapter(
        [
            _snapshot("standby", parsed, progress=0.0),
            _snapshot("printing", parsed, progress=0.2),
            _snapshot("standby", parsed, progress=0.2),
        ],
        gcode="; filament used [g] = 10",
    )
    watcher = Watcher(adapter, conn, bus, engine)

    watcher.tick()
    watcher.tick()
    watcher.tick()

    assert engine.active is None
    row = conn.execute("SELECT state FROM prints ORDER BY id DESC LIMIT 1").fetchone()
    assert row is not None
    assert row[0] == "cancelled"


def test_offline_snapshot_changes_nothing(conn, bus, engine):
    parsed = _parsed_box()
    adapter = FakeAdapter([_snapshot("offline", parsed, connected=False)])
    watcher = Watcher(adapter, conn, bus, engine)

    events = []
    bus.subscribe(lambda name, data: events.append((name, data)))

    before = conn.execute("SELECT COUNT(*) FROM slots").fetchone()[0]
    snapshot = watcher.tick()

    assert snapshot.connected is False
    assert conn.execute("SELECT COUNT(*) FROM slots").fetchone()[0] == before
    assert engine.active is None
    assert events == []


def test_watcher_retries_gcode_fetch_until_success(conn, bus, engine):
    spool = inventory.create_spool(
        conn,
        6,
        colour_hex="#FFFFFF",
        colour_name="White",
        remaining_g=1000.0,
    )
    conn.commit()

    parsed = _parsed_box()
    adapter = RetryFakeAdapter(
        [
            _snapshot("standby", parsed, progress=0.0),
            _snapshot("printing", parsed, progress=0.0),
            _snapshot("complete", parsed, progress=1.0),
        ],
        [None, "; filament used [g] = 10"],
    )
    watcher = Watcher(adapter, conn, bus, engine)

    watcher.tick()
    watcher.tick()

    assert engine.active is not None
    assert engine.active["usage_known"] == 0
    assert adapter.fetch_count == 1

    watcher.tick()

    assert engine.active is None
    assert adapter.fetch_count == 2
    assert inventory.get_spool(conn, spool["id"])["remaining_g"] == 990.0

    print_row = conn.execute("SELECT id FROM prints ORDER BY id DESC LIMIT 1").fetchone()
    assert print_row is not None
    usage_row = conn.execute(
        "SELECT source FROM usage WHERE print_id = ?",
        (print_row[0],),
    ).fetchone()
    assert usage_row is not None
    assert usage_row[0] == "gcode"


def test_watcher_give_up_after_five_failed_gcode_retries(conn, bus, engine):
    spool = inventory.create_spool(
        conn,
        6,
        colour_hex="#FFFFFF",
        colour_name="White",
        remaining_g=1000.0,
    )
    conn.commit()

    parsed = _parsed_box()
    adapter = RetryFakeAdapter(
        [
            _snapshot("standby", parsed, progress=0.0),
            _snapshot("printing", parsed, progress=0.0),
            _snapshot("printing", parsed, progress=0.0),
            _snapshot("printing", parsed, progress=0.0),
            _snapshot("printing", parsed, progress=0.0),
            _snapshot("printing", parsed, progress=0.0),
            _snapshot("printing", parsed, progress=0.0),
            _snapshot("complete", parsed, progress=1.0),
        ],
        [None],
    )
    watcher = Watcher(adapter, conn, bus, engine)

    watcher.tick()
    watcher.tick()

    assert engine.active is not None
    assert engine.active["usage_known"] == 0
    assert adapter.fetch_count == 1

    for _ in range(5):
        watcher.tick()

    assert adapter.fetch_count == 6
    assert engine.active is not None
    assert engine.active["usage_known"] == 0

    watcher.tick()

    assert adapter.fetch_count == 6
    assert engine.active is None
    assert inventory.get_spool(conn, spool["id"])["remaining_g"] == 1000.0

    print_row = conn.execute(
        "SELECT id, usage_known FROM prints ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert print_row is not None
    assert print_row[1] == 0

    usage_count = conn.execute(
        "SELECT COUNT(*) FROM usage WHERE print_id = ?",
        (print_row[0],),
    ).fetchone()[0]
    assert usage_count == 0


def test_no_cfs_print_charges_loaded_spool(conn, bus, engine):
    spool = inventory.create_spool(
        conn,
        6,
        colour_hex="#FFFFFF",
        colour_name="White",
        remaining_g=1000.0,
    )
    storage.load_spool(conn, spool["id"])
    conn.commit()

    adapter = FakeAdapter(
        [
            PrinterSnapshot(connected=True, state="standby", filename="no_cfs.gcode", progress=0.0, slots=[], loaded_slot=0),
            PrinterSnapshot(connected=True, state="printing", filename="no_cfs.gcode", progress=0.0, slots=[], loaded_slot=0),
            PrinterSnapshot(connected=True, state="complete", filename="no_cfs.gcode", progress=1.0, slots=[], loaded_slot=0),
        ],
        gcode="; filament used [g] = 704.37, 0.0",
    )
    watcher = Watcher(adapter, conn, bus, engine)

    watcher.tick()
    watcher.tick()
    assert engine.active is not None
    watcher.tick()

    assert engine.active is None
    assert inventory.get_spool(conn, spool["id"])["remaining_g"] == 295.6


def test_no_cfs_print_without_loaded_spool_deducts_nothing(conn, bus, engine):
    adapter = FakeAdapter(
        [
            PrinterSnapshot(connected=True, state="standby", filename="empty.gcode", progress=0.0, slots=[], loaded_slot=None),
            PrinterSnapshot(connected=True, state="printing", filename="empty.gcode", progress=0.0, slots=[], loaded_slot=None),
            PrinterSnapshot(connected=True, state="complete", filename="empty.gcode", progress=1.0, slots=[], loaded_slot=None),
        ],
        gcode="; filament used [g] = 10.0, 20.0",
    )
    watcher = Watcher(adapter, conn, bus, engine)

    watcher.tick()
    watcher.tick()
    assert engine.active is not None
    watcher.tick()

    assert engine.active is None
    print_row = conn.execute("SELECT usage_known FROM prints ORDER BY id DESC LIMIT 1").fetchone()
    assert print_row is not None
    assert print_row[0] == 1
    usage_count = conn.execute("SELECT COUNT(*) FROM usage").fetchone()[0]
    assert usage_count == 0


def test_manual_spool_assignment_survives_unchanged_tag(conn, bus, engine):
    white = inventory.create_spool(
        conn,
        6,
        colour_hex="#FFFFFF",
        colour_name="White",
        remaining_g=1000.0,
    )
    black = inventory.create_spool(
        conn,
        3,
        colour_hex="#000000",
        colour_name="Black",
        remaining_g=1000.0,
    )
    conn.commit()

    parsed = _parsed_box()
    adapter = FakeAdapter([_snapshot("standby", parsed)])
    watcher = Watcher(adapter, conn, bus, engine)

    events = []
    bus.subscribe(lambda name, data: events.append((name, data)))

    watcher.tick()

    row = conn.execute(
        "SELECT spool_id FROM slots WHERE printer_id = 1 AND slot_no = 1"
    ).fetchone()
    assert row[0] == white["id"]

    conn.execute(
        "UPDATE slots SET spool_id = ? WHERE printer_id = 1 AND slot_no = 1",
        (black["id"],),
    )
    conn.commit()

    events.clear()
    watcher.tick()

    row = conn.execute(
        "SELECT spool_id FROM slots WHERE printer_id = 1 AND slot_no = 1"
    ).fetchone()
    assert row[0] == black["id"]
    assert [event for event in events if event[0] == "slot_changed"] == []
