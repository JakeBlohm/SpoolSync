import json
from pathlib import Path

import httpx
import pytest

from spoolsync.printer.adapter import PrinterSnapshot, make_adapter
from spoolsync.printer.creality_ws import CrealityWsAdapter
from spoolsync.printer.fake import FakeAdapter
from spoolsync.printer.moonraker import MoonrakerAdapter


def _stock_box() -> dict:
    path = Path(__file__).resolve().parent / "fixtures" / "box_stock.json"
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    return data["result"]["status"]["box"]


def test_fake_adapter_order_and_repeat():
    s1 = PrinterSnapshot(connected=True, state="standby")
    s2 = PrinterSnapshot(connected=True, state="printing", filename="a.gcode", progress=0.5)
    s3 = PrinterSnapshot(connected=True, state="complete", filename="a.gcode", progress=1.0)

    fa = FakeAdapter([s1, s2, s3])

    assert fa.get_snapshot() is s1
    assert fa.get_snapshot() is s2
    assert fa.get_snapshot() is s3
    assert fa.get_snapshot() is s3


def test_fake_adapter_fetch_gcode():
    fa = FakeAdapter([], gcode={"file.gcode": "M105"})

    assert fa.fetch_gcode("file.gcode") == "M105"
    assert fa.fetch_gcode("missing.gcode") is None


def test_fake_adapter_demo():
    fa = FakeAdapter.demo()
    snap = fa.get_snapshot()

    assert snap.connected is True
    assert snap.state == "standby"
    assert len(snap.slots) == 4
    assert snap.slots[0].serial == "000100"
    assert snap.slots[0].present is True


def test_make_adapter_fake():
    cfg = {"printer": {"adapter": "fake"}}
    adapter = make_adapter(cfg)

    assert isinstance(adapter, FakeAdapter)


def test_make_adapter_creality_ws():
    cfg = {"printer": {"adapter": "creality_ws", "host": "127.0.0.1"}}
    adapter = make_adapter(cfg)

    assert isinstance(adapter, CrealityWsAdapter)


def test_make_adapter_unknown():
    cfg = {"printer": {"adapter": "nonexistent"}}

    with pytest.raises(ValueError):
        make_adapter(cfg)


def test_moonraker_port_probe():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if ":7125" in str(request.url):
            return httpx.Response(503)
        return httpx.Response(200, json={"result": {"klipper_state": "ready"}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = MoonrakerAdapter("127.0.0.1", 0, client=client)

    assert adapter.info()["port"] == 4408
    assert any(":7125" in url for url in seen)
    assert any(":4408" in url for url in seen)


def test_moonraker_get_snapshot():
    box = _stock_box()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "result": {
                    "status": {
                        "print_stats": {"state": "printing", "filename": "test.gcode"},
                        "virtual_sdcard": {"progress": 0.25},
                        "box": box,
                    }
                }
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = MoonrakerAdapter("127.0.0.1", 4408, client=client)
    snap = adapter.get_snapshot()

    assert snap.connected is True
    assert snap.state == "printing"
    assert snap.filename == "test.gcode"
    assert snap.progress == 0.25
    assert len(snap.slots) == 4
    assert snap.slots[0].serial == "000001"
    assert snap.slots[2].present is False
    assert snap.loaded_slot is None


def test_moonraker_offline_on_connect_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = MoonrakerAdapter("127.0.0.1", 4408, client=client)
    snap = adapter.get_snapshot()

    assert snap.connected is False
    assert snap.state == "offline"


def test_moonraker_fetch_gcode():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/server/files/gcodes/test.gcode"):
            if request.headers.get("range") == "bytes=0-65535":
                return httpx.Response(206, text="HEAD")
            return httpx.Response(206, text="TAIL")
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = MoonrakerAdapter("127.0.0.1", 4408, client=client)
    text = adapter.fetch_gcode("test.gcode")

    assert text is not None
    assert "HEAD" in text
    assert "TAIL" in text


def test_creality_ws_stub():
    adapter = CrealityWsAdapter("127.0.0.1")
    snap = adapter.get_snapshot()

    assert snap.connected is False
    assert snap.state == "offline"
    assert adapter.fetch_gcode("test.gcode") is None
    assert adapter.info()["adapter"] == "creality_ws"
