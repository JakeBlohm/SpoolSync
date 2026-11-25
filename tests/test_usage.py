from __future__ import annotations

import json
from pathlib import Path

from spoolsync import inventory
from spoolsync import storage
from spoolsync.events import EventBus
from spoolsync.gcode import parse_gcode_usage
from spoolsync.usage import UsageEngine, filament_to_slot

FIXTURES = Path(__file__).parent / "fixtures" / "gcode"


def _read_gcode(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def make_engine(conn, bus=None):
    if bus is None:
        bus = EventBus()
    return UsageEngine(conn, bus)


def _create_spool(conn, preset_id=3, remaining_g=1000.0, low_threshold_g=100.0):
    return inventory.create_spool(
        conn,
        preset_id,
        remaining_g=remaining_g,
        low_threshold_g=low_threshold_g,
    )


def test_complete_single_spool(conn):
    spool = _create_spool(conn, preset_id=3, remaining_g=1000.0, low_threshold_g=50.0)
    text = _read_gcode("orca_single.gcode")
    assert parse_gcode_usage(text)["grams"] == [12.3]

    engine = make_engine(conn)
    print_id = engine.start("orca_single.gcode", text, {1: spool["id"]})
    results = engine.finish("complete", 1.0)

    assert results[0]["remaining_g"] == 987.7

    usage_row = conn.execute(
        "SELECT source FROM usage WHERE print_id = ?",
        (print_id,),
    ).fetchone()
    assert usage_row is not None
    assert usage_row[0] == "gcode"

    print_row = conn.execute(
        "SELECT estimated, state FROM prints WHERE id = ?",
        (print_id,),
    ).fetchone()
    assert tuple(print_row) == (0, "complete")


def test_cancel_at_40_percent(conn):
    spool = _create_spool(conn, remaining_g=1000.0)
    gcode_text = "; filament used [g] = 50\n"

    engine = make_engine(conn)
    print_id = engine.start("test.gcode", gcode_text, {1: spool["id"]})
    results = engine.finish("cancelled", 0.4)

    assert results[0]["remaining_g"] == 980.0

    usage_row = conn.execute(
        "SELECT source FROM usage WHERE print_id = ?",
        (print_id,),
    ).fetchone()
    assert usage_row is not None
    assert usage_row[0] == "partial"

    print_row = conn.execute(
        "SELECT estimated FROM prints WHERE id = ?",
        (print_id,),
    ).fetchone()
    assert print_row[0] == 1


def test_runout_swap(conn):
    spool_a = _create_spool(conn, remaining_g=1000.0)
    spool_b = _create_spool(conn, remaining_g=1000.0)
    gcode_text = "; filament used [g] = 100\n"

    engine = make_engine(conn)
    print_id = engine.start("swap.gcode", gcode_text, {1: spool_a["id"]})
    engine.swap(1, spool_b["id"], 0.5)
    results = engine.finish("complete", 1.0)

    remaining_by_id = {spool["id"]: spool["remaining_g"] for spool in results}
    assert remaining_by_id[spool_a["id"]] == 950.0
    assert remaining_by_id[spool_b["id"]] == 950.0

    print_row = conn.execute(
        "SELECT estimated FROM prints WHERE id = ?",
        (print_id,),
    ).fetchone()
    assert print_row[0] == 1


def test_unknown_usage(conn):
    spool = _create_spool(conn, remaining_g=1000.0)
    text = _read_gcode("no_usage.gcode")

    engine = make_engine(conn)
    print_id = engine.start("no_usage.gcode", text, {1: spool["id"]})
    results = engine.finish("complete", 1.0)

    assert results == []

    usage_count = conn.execute(
        "SELECT COUNT(*) FROM usage WHERE print_id = ?",
        (print_id,),
    ).fetchone()
    assert usage_count[0] == 0

    print_row = conn.execute(
        "SELECT usage_known FROM prints WHERE id = ?",
        (print_id,),
    ).fetchone()
    assert print_row[0] == 0

    after = inventory.get_spool(conn, spool["id"])
    assert after["remaining_g"] == 1000.0


def test_spool_low_event_published(conn):
    bus = EventBus()
    spool = _create_spool(conn, remaining_g=110.0, low_threshold_g=100.0)
    gcode_text = "; filament used [g] = 20\n"

    engine = make_engine(conn, bus)
    engine.start("low.gcode", gcode_text, {1: spool["id"]})
    engine.finish("complete", 1.0)

    low_events = [data for name, data in bus.history if name == "spool_low"]
    assert len(low_events) == 1
    assert low_events[0]["spool_id"] == spool["id"]
    assert low_events[0]["remaining_g"] == 90.0


def test_status_needed_and_idle(conn):
    engine = make_engine(conn)
    assert engine.status() is None

    spool = _create_spool(conn, remaining_g=1000.0)
    gcode_text = "; filament used [g] = 50\n"

    engine.start("status.gcode", gcode_text, {1: spool["id"]})
    engine.update_progress(0.5)

    status = engine.status()
    assert status is not None
    assert status["progress"] == 0.5
    assert status["needed"][0]["grams"] == 25.0


def test_retry_plan_builds_plan_after_unknown_start(conn):
    spool = _create_spool(conn, remaining_g=1000.0)
    engine = make_engine(conn)
    print_id = engine.start("retry.gcode", None, {1: spool["id"]})

    assert engine.active is not None
    assert engine.active["usage_known"] == 0
    assert engine.active["plan"] == {}

    ok = engine.retry_plan("; filament used [g] = 50\n", {1: spool["id"]}, None)

    assert ok is True
    assert engine.active["usage_known"] == 1
    assert engine.active["plan"][1]["grams"] == 50.0
    assert engine.active["plan"][1]["segments"] == [[spool["id"], 0.0]]

    results = engine.finish("complete", 1.0)
    assert results[0]["remaining_g"] == 950.0

    usage_row = conn.execute(
        "SELECT source FROM usage WHERE print_id = ?",
        (print_id,),
    ).fetchone()
    assert usage_row is not None
    assert usage_row[0] == "gcode"


def test_retry_plan_segments_start_at_start_progress(conn):
    spool = _create_spool(conn, remaining_g=1000.0)
    engine = make_engine(conn)
    engine.start("retry.gcode", None, {1: spool["id"]}, progress=0.25)

    ok = engine.retry_plan("; filament used [g] = 100\n", {1: spool["id"]}, None)

    assert ok is True
    assert engine.active["plan"][1]["segments"] == [[spool["id"], 0.25]]

    results = engine.finish("complete", 1.0)
    assert results[0]["remaining_g"] == 925.0


def test_retry_plan_rejects_when_not_needed(conn):
    engine = make_engine(conn)
    assert engine.retry_plan("; filament used [g] = 10\n", {}, None) is False

    spool = _create_spool(conn, remaining_g=1000.0)
    engine.start("known.gcode", "; filament used [g] = 10\n", {1: spool["id"]})
    assert engine.retry_plan("; filament used [g] = 20\n", {1: spool["id"]}, None) is False
    engine.finish("complete", 1.0)

    spool2 = _create_spool(conn, remaining_g=1000.0)
    engine.start("unknown.gcode", None, {1: spool2["id"]})
    assert engine.retry_plan(None, {1: spool2["id"]}, None) is False
    assert engine.active is not None
    assert engine.active["usage_known"] == 0
    engine.finish("cancelled", 0.0)


def test_filament_to_slot():
    assert filament_to_slot(0, 1, 3) == 3
    assert filament_to_slot(2, 4) == 3


def test_no_cfs_charges_loaded_spool(conn):
    spool = _create_spool(conn, remaining_g=1000.0)
    storage.load_spool(conn, spool["id"])

    engine = make_engine(conn)
    print_id = engine.start(
        "no_cfs.gcode",
        "; filament used [g] = 704.37, 0.0\n",
        {0: spool["id"]},
        cfs_connected=False,
    )
    results = engine.finish("complete", 1.0)

    assert results[0]["remaining_g"] == 295.6
    usage_row = conn.execute(
        "SELECT source FROM usage WHERE print_id = ?",
        (print_id,),
    ).fetchone()
    assert usage_row is not None
    assert usage_row[0] == "gcode"


def test_no_cfs_without_loaded_spool_deducts_nothing(conn):
    engine = make_engine(conn)
    print_id = engine.start(
        "no_cfs_empty.gcode",
        "; filament used [g] = 10.0, 20.0\n",
        {},
        cfs_connected=False,
    )
    results = engine.finish("complete", 1.0)

    assert results == []
    usage_count = conn.execute(
        "SELECT COUNT(*) FROM usage WHERE print_id = ?",
        (print_id,),
    ).fetchone()
    assert usage_count[0] == 0

    print_row = conn.execute(
        "SELECT usage_known FROM prints WHERE id = ?",
        (print_id,),
    ).fetchone()
    assert print_row[0] == 1


def test_start_stores_box_meta(conn):
    spool = _create_spool(conn, remaining_g=1000.0)
    engine = make_engine(conn)
    box_meta = {"state": "disconnect", "map": {"T1A": "T1A"}}

    print_id = engine.start(
        "box_meta.gcode",
        "; filament used [g] = 10\n",
        {1: spool["id"]},
        box_meta=box_meta,
    )

    row = conn.execute(
        "SELECT box_meta FROM prints WHERE id = ?",
        (print_id,),
    ).fetchone()
    assert row is not None
    assert row[0] == json.dumps(box_meta)

    engine.finish("complete", 1.0)


def _pla_preset(conn):
    return conn.execute("SELECT id FROM presets WHERE material = 'PLA' ORDER BY id LIMIT 1").fetchone()[0]


TWO_COLOUR = ("; filament used [g] = 30.00, 10.00\n; filament_type = PLA;PLA\n"
              "; filament_colour = #000000;#FFFFFF\n")


def test_manual_swap_charges_each_colour_to_its_spool(conn):
    pid = _pla_preset(conn)
    black = inventory.create_spool(conn, pid, colour_hex="#050505", remaining_g=500)
    white = inventory.create_spool(conn, pid, colour_hex="#FAFAFA", remaining_g=500)
    storage._set_feeding(conn, black["id"])
    engine = make_engine(conn)
    engine.start("two.gcode", TWO_COLOUR, {0: black["id"]}, cfs_connected=False)
    engine.swap(0, white["id"], 0.6)            # paused, unloaded, loaded white
    engine.swap(0, black["id"], 0.8)            # and back again
    engine.finish("complete", 1.0)
    assert inventory.get_spool(conn, black["id"])["remaining_g"] == 470.0
    assert inventory.get_spool(conn, white["id"])["remaining_g"] == 490.0


def test_manual_swap_not_told_uses_clear_stock_match(conn):
    pid = _pla_preset(conn)
    black = inventory.create_spool(conn, pid, colour_hex="#000000", remaining_g=500)
    white = inventory.create_spool(conn, pid, colour_hex="#FFFFFF", remaining_g=500)
    engine = make_engine(conn)
    print_id = engine.start("two.gcode", TWO_COLOUR, {0: black["id"]}, cfs_connected=False)
    engine.finish("complete", 1.0)
    assert inventory.get_spool(conn, black["id"])["remaining_g"] == 470.0
    assert inventory.get_spool(conn, white["id"])["remaining_g"] == 490.0
    assert conn.execute("SELECT estimated FROM prints WHERE id = ?", (print_id,)).fetchone()[0] == 0
