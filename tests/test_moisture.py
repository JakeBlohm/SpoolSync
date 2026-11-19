from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from spoolsync import inventory, moisture, storage


def _make_preset(conn, material: str, moisture_rate=None) -> dict:
    data = {
        "name": material,
        "brand": "Test",
        "material": material,
        "colour_hex": "#FFFFFF",
        "density_g_cm3": 1.24,
        "diameter_mm": 1.75,
        "net_weight_g": 1000,
        "spool_weight_g": 100,
        "cfs_material_code": "100001",
        "cfs_vendor_code": "1000",
    }
    if moisture_rate is not None:
        data["moisture_rate"] = moisture_rate
    return inventory.create_preset(conn, data)


def _make_spool(conn, preset_id: int, remaining_g: float = 500.0) -> dict:
    return inventory.create_spool(conn, preset_id, colour_name="Black", remaining_g=remaining_g)


def _set_moisture(conn, spool_id: int, value: float, updated_at: datetime) -> None:
    conn.execute(
        "UPDATE spools SET moisture = ?, moisture_updated_at = ? WHERE id = ?",
        (value, updated_at.isoformat(timespec="seconds"), spool_id),
    )


def _moisture_row(conn, spool_id: int):
    return conn.execute(
        "SELECT moisture, moisture_updated_at, dried_at FROM spools WHERE id = ?",
        (spool_id,),
    ).fetchone()


def test_rate_for_uses_preset_material_and_override():
    assert moisture.rate_for({"material": "PLA", "moisture_rate": None}) == pytest.approx(1 / 30)
    assert moisture.rate_for({"material": "TPU", "moisture_rate": None}) == pytest.approx(1 / 5)
    assert moisture.rate_for({"material": "Unknown", "moisture_rate": None}) == pytest.approx(1 / 14)
    assert moisture.rate_for({"material": "PLA", "moisture_rate": 0.25}) == pytest.approx(0.25)
    assert moisture.rate_for(None) == pytest.approx(1 / 14)


def test_advance_drying_container_and_clamps():
    assert moisture.advance(0.0, 1 / 30, "exposed", 30 * 24) == pytest.approx(1.0)
    assert moisture.advance(0.0, 1 / 5, "container", 4 * 24) == pytest.approx(0.2)
    assert moisture.advance(1.0, 0.0, "drying", 2) == pytest.approx(0.5)
    assert moisture.advance(0.5, 0.0, "drying", 10) == pytest.approx(0.0)
    assert moisture.advance(1.0, 1 / 30, "exposed", 100 * 24) == pytest.approx(1.5)
    assert moisture.advance(1.5, 1 / 30, "exposed", 24) == pytest.approx(1.5)


def test_status_thresholds():
    assert moisture.status(0.0) == "dry"
    assert moisture.status(0.49) == "dry"
    assert moisture.status(0.5) == "ok"
    assert moisture.status(0.99) == "ok"
    assert moisture.status(1.0) == "needs drying"


def test_current_pla_exposed_30_days(conn):
    preset = _make_preset(conn, "PLA")
    spool = _make_spool(conn, preset["id"])
    start = datetime(2026, 1, 1, 0, 0, 0)
    _set_moisture(conn, spool["id"], 0.0, start)

    value = moisture.current(conn, inventory.get_spool(conn, spool["id"]), now=start + timedelta(days=30))

    assert value == pytest.approx(1.0)
    row = _moisture_row(conn, spool["id"])
    assert row["moisture"] == pytest.approx(0.0)
    assert row["moisture_updated_at"] == start.isoformat(timespec="seconds")


def test_current_tpu_container_4_days(conn):
    preset = _make_preset(conn, "TPU")
    spool = _make_spool(conn, preset["id"])
    start = datetime(2026, 1, 1, 0, 0, 0)
    _set_moisture(conn, spool["id"], 0.0, start)

    slot = storage.create_slot(conn, "Container", protection="container")
    storage.move_spool(conn, spool["id"], slot["id"], now=start)

    value = moisture.current(conn, inventory.get_spool(conn, spool["id"]), now=start + timedelta(days=4))

    assert value == pytest.approx(0.2)


def test_current_drying_two_hours_from_one(conn):
    preset = _make_preset(conn, "PLA")
    spool = _make_spool(conn, preset["id"])
    start = datetime(2026, 1, 1, 0, 0, 0)
    _set_moisture(conn, spool["id"], 1.0, start)

    slot = storage.create_slot(conn, "Dry", protection="drying")
    storage.move_spool(conn, spool["id"], slot["id"], now=start)

    value = moisture.current(conn, inventory.get_spool(conn, spool["id"]), now=start + timedelta(hours=2))

    assert value == pytest.approx(0.5)


def test_current_clamps_at_zero_and_max(conn):
    preset = _make_preset(conn, "PLA")
    spool = _make_spool(conn, preset["id"])
    start = datetime(2026, 1, 1, 0, 0, 0)

    _set_moisture(conn, spool["id"], 0.5, start)
    slot = storage.create_slot(conn, "Dry", protection="drying")
    storage.move_spool(conn, spool["id"], slot["id"], now=start)
    assert moisture.current(conn, inventory.get_spool(conn, spool["id"]), now=start + timedelta(hours=10)) == pytest.approx(0.0)

    storage.move_spool(conn, spool["id"], None, now=start)
    _set_moisture(conn, spool["id"], 1.0, start)
    assert moisture.current(conn, inventory.get_spool(conn, spool["id"]), now=start + timedelta(days=100)) == pytest.approx(1.5)


def test_update_spool_writes_moisture_and_time(conn):
    preset = _make_preset(conn, "PLA")
    spool = _make_spool(conn, preset["id"])
    start = datetime(2026, 1, 1, 0, 0, 0)
    _set_moisture(conn, spool["id"], 0.0, start)

    updated_at = start + timedelta(days=30)
    value = moisture.update_spool(conn, spool["id"], now=updated_at)

    assert value == pytest.approx(1.0)
    row = _moisture_row(conn, spool["id"])
    assert row["moisture"] == pytest.approx(1.0)
    assert row["moisture_updated_at"] == updated_at.isoformat(timespec="seconds")


def test_tick_all_updates_only_non_archived(conn):
    preset = _make_preset(conn, "PLA")
    active = _make_spool(conn, preset["id"])
    archived = _make_spool(conn, preset["id"])
    inventory.archive_spool(conn, archived["id"])

    start = datetime(2026, 1, 1, 0, 0, 0)
    _set_moisture(conn, active["id"], 0.0, start)
    _set_moisture(conn, archived["id"], 0.0, start)

    updated_at = start + timedelta(days=30)
    count = moisture.tick_all(conn, now=updated_at)

    assert count == 1
    assert _moisture_row(conn, active["id"])["moisture"] == pytest.approx(1.0)
    assert _moisture_row(conn, archived["id"])["moisture"] == pytest.approx(0.0)


def test_mark_dried_sets_zero_and_timestamps(conn):
    preset = _make_preset(conn, "PLA")
    spool = _make_spool(conn, preset["id"])
    start = datetime(2026, 1, 1, 0, 0, 0)
    _set_moisture(conn, spool["id"], 1.0, start)

    dried_at = start + timedelta(days=2)
    result = moisture.mark_dried(conn, spool["id"], now=dried_at)

    assert result is not None
    row = _moisture_row(conn, spool["id"])
    assert row["moisture"] == pytest.approx(0.0)
    assert row["moisture_updated_at"] == dried_at.isoformat(timespec="seconds")
    assert row["dried_at"] == dried_at.isoformat(timespec="seconds")


def test_move_exposed_to_drying_accrues_exposed_time_first(conn):
    preset = _make_preset(conn, "PLA")
    spool = _make_spool(conn, preset["id"])
    start = datetime(2026, 1, 1, 0, 0, 0)
    _set_moisture(conn, spool["id"], 0.0, start)

    slot = storage.create_slot(conn, "Dry", protection="drying")
    moved_at = start + timedelta(days=30)
    storage.move_spool(conn, spool["id"], slot["id"], now=moved_at)

    row = _moisture_row(conn, spool["id"])
    assert row["moisture"] == pytest.approx(1.0)
    assert row["moisture_updated_at"] == moved_at.isoformat(timespec="seconds")

    value = moisture.current(conn, inventory.get_spool(conn, spool["id"]), now=moved_at + timedelta(hours=2))
    assert value == pytest.approx(0.5)


def test_api_spool_has_moisture_and_dried_endpoint(client):
    presets = client.get("/api/presets").json()
    preset = next(item for item in presets if item["material"] == "PLA")
    spool = client.post(
        "/api/spools",
        json={"preset_id": preset["id"], "colour_name": "Black", "remaining_g": 500},
    ).json()

    got = client.get(f"/api/spools/{spool['id']}").json()
    assert got["moisture"] == pytest.approx(0.0)
    assert got["moisture_status"] == "dry"

    dried = client.post(f"/api/spools/{spool['id']}/dried").json()
    assert dried["moisture"] == pytest.approx(0.0)
    assert dried["moisture_status"] == "dry"


def test_api_patch_preset_accepts_moisture_rate_null(client):
    presets = client.get("/api/presets").json()
    preset = presets[0]

    updated = client.patch(f"/api/presets/{preset['id']}", json={"moisture_rate": 0.25}).json()
    assert updated["moisture_rate"] == pytest.approx(0.25)

    cleared = client.patch(f"/api/presets/{preset['id']}", json={"moisture_rate": None}).json()
    assert cleared["moisture_rate"] is None
