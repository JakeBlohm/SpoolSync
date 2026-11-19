from __future__ import annotations

from datetime import datetime, timedelta

from spoolsync.control import HeaterGuard
from spoolsync.printer.fake import FakeAdapter


T0 = datetime(2026, 11, 19, 14, 0, 0)


def _adapter():
    return FakeAdapter([])


def test_turns_heaters_off_after_timeout_without_a_print():
    guard, adapter = HeaterGuard(30), _adapter()
    guard.arm(T0)
    assert guard.info()["auto_off_at"] == "2026-11-19T14:30:00"
    assert guard.tick(adapter, "standby", T0 + timedelta(minutes=29)) is False
    assert adapter.gcode_log == []
    assert guard.tick(adapter, "standby", T0 + timedelta(minutes=30)) is True
    assert adapter.gcode_log == ["M104 S0\nM140 S0"]
    assert guard.info()["auto_off_at"] is None
    assert "14:30" in guard.info()["message"]


def test_a_print_starting_disarms_it():
    guard, adapter = HeaterGuard(30), _adapter()
    guard.arm(T0)
    guard.tick(adapter, "printing", T0 + timedelta(minutes=5))
    assert guard.tick(adapter, "complete", T0 + timedelta(hours=2)) is False
    assert adapter.gcode_log == []


def test_unreachable_printer_retries_next_tick():
    guard, adapter = HeaterGuard(30), _adapter()
    adapter.run_gcode = lambda script: False
    guard.arm(T0)
    assert guard.tick(adapter, "standby", T0 + timedelta(minutes=31)) is False
    assert guard.info()["auto_off_at"] is not None


def test_temp_route_arms_and_status_reports_it(client):
    adapter = client.app.state.adapter
    adapter.status = {"print_stats": {"state": "standby"}}
    r = client.post("/api/control/temp", json={"heater": "extruder", "target": 210})
    assert r.status_code == 200
    info = client.get("/api/control/status").json()["heater_auto_off"]
    assert info["auto_off_at"] is not None
    client.app.state.heater_guard.armed_at = None
    client.post("/api/control/temp", json={"heater": "bed", "target": 0})
    assert client.app.state.heater_guard.armed_at is None
