"""Regression: an open dashboard WebSocket must not stop SpoolSync from shutting down
(it used to hang until systemd killed it, ~90 s on every update)."""
import asyncio, os, signal, socket, subprocess, sys, time

import pytest

websockets = pytest.importorskip("websockets")


def _free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def test_shutdown_with_open_websocket(tmp_path):
    cfg = tmp_path / "c.yaml"
    cfg.write_text(f"demo: true\ndb_path: {tmp_path / 's.db'}\n")
    port = _free_port()
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "spoolsync.app:app", "--port", str(port)],
                         env={**os.environ, "SPOOLSYNC_CONFIG": str(cfg)},
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        async def run():
            for _ in range(100):
                try:
                    ws = await websockets.connect(f"ws://127.0.0.1:{port}/ws")
                    break
                except OSError:
                    await asyncio.sleep(0.2)
            await ws.recv()
            p.send_signal(signal.SIGTERM)
            t = time.time()
            await asyncio.to_thread(p.wait, 15)
            return time.time() - t

        assert asyncio.run(run()) < 10
    finally:
        if p.poll() is None:
            p.kill()
