"""Drying time per material / preset."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from spoolsync import inventory, moisture, storage


def test_material_defaults_and_family():
    assert moisture.dry_hours_for({"material": "PLA"}) == 4
    assert moisture.dry_hours_for({"material": "PETG"}) == 8
    assert moisture.dry_hours_for({"material": "PETG-CF"}) == 8
    assert moisture.dry_hours_for({"material": "TPU 95A"}) == 6
    assert moisture.dry_hours_for({"material": "Mystery"}) == moisture.DEFAULT_DRY_HOURS
    assert moisture.dry_hours_for({"material": "PETG", "dry_hours": 10}) == 10
    assert moisture.rate_for({"material": "TPU-95A"}) == pytest.approx(1 / 5)


def test_petg_takes_twice_as_long_as_pla_in_the_dryer():
    pla = moisture.advance(1.0, 1 / 30, "drying", 4, moisture.dry_hours_for({"material": "PLA"}))
    petg = moisture.advance(1.0, 1 / 14, "drying", 4, moisture.dry_hours_for({"material": "PETG"}))
    assert pla == 0 and petg == pytest.approx(0.5)


def test_preset_dry_hours_saved_and_validated(conn):
    pid = inventory.list_presets(conn)[0]["id"]
    assert inventory.update_preset(conn, pid, {"dry_hours": 9})["dry_hours"] == 9
    assert inventory.update_preset(conn, pid, {"dry_hours": ""})["dry_hours"] is None
    with pytest.raises(ValueError):
        inventory.update_preset(conn, pid, {"dry_hours": 0})


def test_spool_in_dryer_reports_time_left(conn):
    from spoolsync.api import _spool_with_place
    pid = next(p["id"] for p in inventory.list_presets(conn) if p["material"] == "PETG")
    sid = inventory.create_spool(conn, pid)["id"]
    group = storage.create_group(conn, "S4", 1, protection="drying")
    slot = storage.list_storage(conn)["groups"][0]["slots"][0]["id"]
    storage.move_spool(conn, sid, slot)
    now = datetime.now().isoformat(timespec="seconds")
    conn.execute("UPDATE spools SET moisture = 1.0, moisture_updated_at = ? WHERE id = ?", (now, sid))
    conn.commit()
    s = _spool_with_place(conn, inventory.get_spool(conn, sid))
    assert s["place"]["protection"] == "drying"
    assert s["dry_in_h"] == pytest.approx(8, abs=0.2)          # PETG: 8 h from "needs drying"
    inventory.update_preset(conn, pid, {"dry_hours": 10})
    s = _spool_with_place(conn, inventory.get_spool(conn, sid))
    assert s["dry_in_h"] == pytest.approx(10, abs=0.2)
