from __future__ import annotations

import asyncio
import threading

import pytest

from spoolsync import rtc_proxy


def test_enabled_only_for_rtc_paths():
    assert rtc_proxy.enabled({"camera": {"go2rtc_url": "/rtc/stream.html?src=k2&mode=mse"}})
    assert not rtc_proxy.enabled({"camera": {"go2rtc_url": "http://192.168.1.20:1984/stream.html?src=k2"}})
    assert not rtc_proxy.enabled({})
    assert rtc_proxy.local_base({}) == "http://127.0.0.1:1984"


def test_off_by_default(client):
    assert client.get("/rtc/api/streams").status_code == 404


@pytest.fixture
def fake_go2rtc():
    """A local websocket echo server standing in for go2rtc (loopback only)."""
    from websockets.asyncio.server import serve

    loop = asyncio.new_event_loop()
    ready = threading.Event()
    state = {}

    async def handler(ws):
        state["path"] = ws.request.path
        async for msg in ws:
            await ws.send(b"echo:" + (msg if isinstance(msg, bytes) else msg.encode()))

    async def main():
        async with serve(handler, "127.0.0.1", 0) as server:
            state["port"] = server.sockets[0].getsockname()[1]
            state["stop"] = asyncio.get_running_loop().create_future()
            ready.set()
            await state["stop"]

    t = threading.Thread(target=lambda: loop.run_until_complete(main()), daemon=True)
    t.start()
    ready.wait(5)
    yield state
    loop.call_soon_threadsafe(state["stop"].set_result, None)
    t.join(5)


def test_websocket_passes_through(client, fake_go2rtc):
    cfg = client.app.state.cfg
    cfg["camera"]["go2rtc_url"] = "/rtc/stream.html?src=k2&mode=mse"
    cfg["camera"]["go2rtc_local"] = f"http://127.0.0.1:{fake_go2rtc['port']}"
    with client.websocket_connect("/rtc/api/ws?src=k2") as ws:
        ws.send_text("hi")
        assert ws.receive_bytes() == b"echo:hi"
    assert fake_go2rtc["path"] == "/api/ws?src=k2"
