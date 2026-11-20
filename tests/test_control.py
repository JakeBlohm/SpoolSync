from __future__ import annotations

import json

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient

from spoolsync.app import create_app
from spoolsync.control import (
    ControlError,
    home,
    jog,
    run_macro,
    set_light,
    set_temp,
    status,
)
from spoolsync.printer.fake import FakeAdapter
from spoolsync.printer.moonraker import MoonrakerAdapter


def _printer_status(
    state: str = "standby",
    homed_axes: str = "XYZ",
    position=(0.0, 0.0, 0.0),
    extruder_temp: float = 25.0,
    extruder_target: float = 0.0,
    bed_temp: float = 25.0,
    bed_target: float = 0.0,
    chamber_temp: float = 25.0,
    led: float = 0.0,
    fan0: float = 0.0,
) -> dict:
    return {
        "print_stats": {"state": state},
        "toolhead": {"homed_axes": homed_axes, "position": list(position)},
        "extruder": {"temperature": extruder_temp, "target": extruder_target},
        "heater_bed": {"temperature": bed_temp, "target": bed_target},
        "temperature_sensor chamber_temp": {"temperature": chamber_temp},
        "output_pin LED": {"value": led},
        "output_pin fan0": {"value": fan0},
    }


def _fake_adapter(status: dict | None = None) -> FakeAdapter:
    adapter = FakeAdapter([])
    adapter.status = status
    return adapter


def test_status_offline():
    adapter = _fake_adapter(None)
    assert status(adapter) == {"online": False}


def test_status_online():
    adapter = _fake_adapter(
        _printer_status(
            state="printing",
            homed_axes="XZ",
            position=(1.0, 2.0, 3.0),
            extruder_temp=210.5,
            extruder_target=210.0,
            bed_temp=60.0,
            bed_target=60.0,
            chamber_temp=45.5,
            led=1.0,
            fan0=0.5,
        )
    )

    result = status(adapter)

    assert result["online"] is True
    assert result["state"] == "printing"
    assert result["homed_axes"] == "XZ"
    assert result["position"] == [1.0, 2.0, 3.0]
    assert result["extruder"] == {"temp": 210.5, "target": 210.0}
    assert result["bed"] == {"temp": 60.0, "target": 60.0}
    assert result["chamber_temp"] == 45.5
    assert result["light"] is True
    assert result["part_fan"] == 0.5


def test_demo_adapter_status_online():
    from spoolsync.printer.fake import FakeAdapter
    from spoolsync import control

    adapter = FakeAdapter.demo()
    s = control.status(adapter)
    assert s["online"] is True
    assert s["light"] is False
    control.set_light(adapter, True)
    s2 = control.status(adapter)
    assert s2["light"] is True


def test_home_xy_script():
    adapter = _fake_adapter(_printer_status())
    assert home(adapter, "XY") is True
    assert adapter.gcode_log == ["G28 X Y"]


def test_home_invalid_axes():
    adapter = _fake_adapter(_printer_status())
    with pytest.raises(ValueError):
        home(adapter, "X")


def test_jog_x_10_when_homed():
    adapter = _fake_adapter(_printer_status(homed_axes="XYZ"))
    assert jog(adapter, "X", 10) is True
    assert adapter.gcode_log == ["G91\nG1 X10 F6000\nG90"]


def test_jog_before_homing_is_409():
    adapter = _fake_adapter(_printer_status(homed_axes=""))
    with pytest.raises(ControlError) as excinfo:
        jog(adapter, "X", 10)
    assert excinfo.value.status == 409
    assert excinfo.value.message == "home first"


def test_home_jog_macro_while_printing_are_409():
    cfg = {"control": {"macros": [{"name": "Motors off", "gcode": "M84"}]}}
    adapter = _fake_adapter(_printer_status(state="printing"))

    with pytest.raises(ControlError) as home_error:
        home(adapter, "XYZ")
    assert home_error.value.status == 409
    assert home_error.value.message == "printer is busy"

    with pytest.raises(ControlError) as jog_error:
        jog(adapter, "X", 10)
    assert jog_error.value.status == 409
    assert jog_error.value.message == "printer is busy"

    with pytest.raises(ControlError) as macro_error:
        run_macro(adapter, cfg, "Motors off")
    assert macro_error.value.status == 409
    assert macro_error.value.message == "printer is busy"

    assert adapter.gcode_log == []


def test_set_temp_extruder_out_of_range_is_400():
    adapter = _fake_adapter(_printer_status())
    with pytest.raises(ValueError):
        set_temp(adapter, "extruder", 310)
    assert adapter.gcode_log == []


def test_set_temp_bed_60():
    adapter = _fake_adapter(_printer_status())
    assert set_temp(adapter, "bed", 60) is True
    assert adapter.gcode_log == ["M140 S60"]


def test_set_light_on_allowed_while_printing():
    adapter = _fake_adapter(_printer_status(state="printing"))
    assert set_light(adapter, True) is True
    assert adapter.gcode_log == ["SET_PIN PIN=LED VALUE=1"]


def test_macro_motors_off():
    cfg = {"control": {"macros": [{"name": "Motors off", "gcode": "M84"}]}}
    adapter = _fake_adapter(_printer_status())
    assert run_macro(adapter, cfg, "Motors off") is True
    assert adapter.gcode_log == ["M84"]


def test_moonraker_query_encodes_object_names():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["query"] = request.url.query.decode("ascii")
        return httpx.Response(
            200,
            json={"result": {"status": {"output_pin LED": {"value": 1}}}},
        )

    adapter = MoonrakerAdapter(
        "127.0.0.1",
        7125,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    result = adapter.query(["output_pin LED", "temperature_sensor chamber_temp"])

    assert seen["path"] == "/printer/objects/query"
    assert "output_pin%20LED" in seen["query"]
    assert "temperature_sensor%20chamber_temp" in seen["query"]
    assert result == {"output_pin LED": {"value": 1}}


def test_moonraker_run_gcode_posts_json():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(200)

    adapter = MoonrakerAdapter(
        "127.0.0.1",
        7125,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    assert adapter.run_gcode("G28") is True
    assert seen["method"] == "POST"
    assert seen["path"] == "/printer/gcode/script"
    assert seen["body"] == {"script": "G28"}


def _control_app(tmp_path) -> TestClient:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "demo": False,
                "database": {"path": str(tmp_path / "test.db")},
                "printer": {
                    "adapter": "fake",
                    "host": "",
                    "port": 0,
                    "poll_seconds": 3600,
                },
                "control": {
                    "enabled": True,
                    "macros": [{"name": "Motors off", "gcode": "M84"}],
                },
            },
            sort_keys=False,
        )
    )
    app = create_app(str(config_path))
    return TestClient(app)


def test_control_disabled_routes_404(tmp_path):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "demo": False,
                "database": {"path": str(tmp_path / "test.db")},
                "printer": {
                    "adapter": "fake",
                    "host": "",
                    "port": 0,
                    "poll_seconds": 3600,
                },
                "control": {"enabled": False, "macros": []},
            },
            sort_keys=False,
        )
    )

    app = create_app(str(config_path))
    with TestClient(app) as client:
        assert client.get("/api/control/status").status_code == 404
        assert (
            client.post("/api/control/home", json={"axes": "XYZ"}).status_code
            == 404
        )


def test_control_status_route(tmp_path):
    with _control_app(tmp_path) as client:
        resp = client.get("/api/control/status")
        assert resp.status_code == 200
        data = resp.json()
        assert data["online"] is True
        assert data["state"] == "standby"
        assert data["light"] is False


def test_control_home_route(tmp_path):
    with _control_app(tmp_path) as client:
        resp = client.post("/api/control/home", json={"axes": "XY"})
        assert resp.status_code == 200


def test_control_jog_route(tmp_path):
    with _control_app(tmp_path) as client:
        resp = client.post(
            "/api/control/jog", json={"axis": "X", "distance": 10}
        )
        assert resp.status_code == 409


def test_control_temp_route(tmp_path):
    with _control_app(tmp_path) as client:
        resp = client.post(
            "/api/control/temp", json={"heater": "bed", "target": 60}
        )
        assert resp.status_code == 200


def test_control_temp_route_invalid(tmp_path):
    with _control_app(tmp_path) as client:
        resp = client.post(
            "/api/control/temp", json={"heater": "extruder", "target": 310}
        )
        assert resp.status_code == 400


def test_control_light_route(tmp_path):
    with _control_app(tmp_path) as client:
        resp = client.post("/api/control/light", json={"on": True})
        assert resp.status_code == 200


def test_control_macro_route(tmp_path):
    with _control_app(tmp_path) as client:
        resp = client.post("/api/control/macro", json={"name": "Motors off"})
        assert resp.status_code == 200


def test_status_reads_klippers_temperature_field():
    """Real Moonraker shape (K2, 20 Nov 2026): readings are `temperature`, not `temp` -
    reading `temp` showed 0 °C for nozzle, bed and chamber on the real printer."""
    from spoolsync.control import status
    from spoolsync.printer.fake import FakeAdapter

    adapter = FakeAdapter([])
    adapter.status = {
        "print_stats": {"state": "standby"},
        "toolhead": {"homed_axes": "", "position": [0, 0, 0, 0]},
        "extruder": {"temperature": 187.43, "target": 210.0, "power": 0.8},
        "heater_bed": {"temperature": 41.27, "target": 60.0, "power": 1.0},
        "temperature_sensor chamber_temp": {"temperature": 27.96, "measured_min_temp": 20.1},
        "output_pin LED": {"value": 1.0},
        "output_pin fan0": {"value": 0.0},
    }
    s = status(adapter)
    assert s["extruder"] == {"temp": 187.4, "target": 210.0}
    assert s["bed"] == {"temp": 41.3, "target": 60.0}
    assert s["chamber_temp"] == 28.0
    assert s["light"] is True
