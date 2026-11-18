import hashlib
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from spoolsync import config
from spoolsync.app import create_app
from spoolsync.orca_proxy import make_router, printer_base_url


class _FakeMoonraker(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/server/info"):
            self.server.last_accept_encoding = self.headers.get("Accept-Encoding")
            self._send_json(200, {"result": {"klippy_state": "ready"}})
        elif self.path.startswith("/api/version"):
            self._send_json(
                200,
                {"server": "1.1.0", "api": "0.1", "text": "OctoPrint 1.1.0"},
            )
        elif self.path.startswith("/printer/objects/query"):
            query = self.path.split("?", 1)[1] if "?" in self.path else ""
            self._send_json(200, {"query": query})
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

    def do_POST(self):
        if self.path.startswith("/server/files/upload") or self.path.startswith(
            "/api/files/local"
        ):
            length = int(self.headers["Content-Length"])
            digest = hashlib.sha256()
            total = 0
            remaining = length
            while remaining > 0:
                chunk = self.rfile.read(min(1024 * 1024, remaining))
                if not chunk:
                    break
                digest.update(chunk)
                total += len(chunk)
                remaining -= len(chunk)
            self._send_json(201, {"bytes": total, "sha256": digest.hexdigest()})
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()


@pytest.fixture
def fake_moonraker():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FakeMoonraker)
    server.last_accept_encoding = None
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
    thread.join(timeout=1)


def _make_app(server: ThreadingHTTPServer) -> FastAPI:
    app = FastAPI()
    app.include_router(make_router(f"http://127.0.0.1:{server.server_address[1]}"))
    return app


def _write_config(tmp_path, enabled: bool, port: int, token: str = ""):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        f"""
api:
  token: "{token}"
demo: false
database:
  path: spoolsync.db
printer:
  adapter: fake
  host: 127.0.0.1
  port: {port}
  poll_seconds: 3600
orca_proxy:
  enabled: {str(enabled).lower()}
"""
    )
    return config_path


def test_server_info_passthrough(fake_moonraker):
    with TestClient(_make_app(fake_moonraker)) as client:
        response = client.get("/server/info")

    assert response.status_code == 200
    assert response.json() == {"result": {"klippy_state": "ready"}}


def test_printer_objects_query_keeps_query(fake_moonraker):
    with TestClient(_make_app(fake_moonraker)) as client:
        response = client.get("/printer/objects/query?print_stats&virtual_sdcard")

    assert response.status_code == 200
    assert response.json() == {"query": "print_stats&virtual_sdcard"}


def test_api_version_passthrough(fake_moonraker):
    with TestClient(_make_app(fake_moonraker)) as client:
        response = client.get("/api/version")

    assert response.status_code == 200
    assert response.json() == {
        "server": "1.1.0",
        "api": "0.1",
        "text": "OctoPrint 1.1.0",
    }


def test_printer_base_url_uses_first_moonraker_port():
    cfg = {"printer": {"host": "10.0.0.5", "port": 0}}
    assert printer_base_url(cfg) == f"http://10.0.0.5:{config.MOONRAKER_PORTS[0]}"


def test_upload_small_sha256(fake_moonraker):
    body = b"spoolsync-orca-upload"
    with TestClient(_make_app(fake_moonraker)) as client:
        response = client.post("/server/files/upload", content=body)

    assert response.status_code == 201
    assert response.json() == {
        "bytes": len(body),
        "sha256": hashlib.sha256(body).hexdigest(),
    }


def test_printer_down_returns_502():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    app = FastAPI()
    app.include_router(make_router(f"http://127.0.0.1:{port}"))
    with TestClient(app) as client:
        response = client.get("/server/info")

    assert response.status_code == 502
    assert response.json() == {"error": "printer unreachable"}


def test_50mb_upload_server_files(fake_moonraker):
    body = bytes(range(256)) * (50 * 1024 * 1024 // 256)
    expected_sha = hashlib.sha256(body).hexdigest()
    expected_len = len(body)

    with TestClient(_make_app(fake_moonraker)) as c:
        r = c.post("/server/files/upload", content=body)

    assert r.status_code == 201
    data = r.json()
    assert data["bytes"] == expected_len
    assert data["sha256"] == expected_sha


def test_50mb_upload_api_files_local(fake_moonraker):
    body = bytes(range(256)) * (50 * 1024 * 1024 // 256)
    expected_sha = hashlib.sha256(body).hexdigest()
    expected_len = len(body)

    with TestClient(_make_app(fake_moonraker)) as c:
        r = c.post("/api/files/local", content=body)

    assert r.status_code == 201
    data = r.json()
    assert data["bytes"] == expected_len
    assert data["sha256"] == expected_sha


def test_create_app_enabled_proxies_server_info(fake_moonraker, tmp_path):
    config_path = _write_config(tmp_path, True, fake_moonraker.server_address[1])
    with TestClient(create_app(str(config_path))) as client:
        response = client.get("/server/info")

    assert response.status_code == 200
    assert response.json() == {"result": {"klippy_state": "ready"}}


def test_create_app_enabled_proxies_api_version(fake_moonraker, tmp_path):
    config_path = _write_config(tmp_path, True, fake_moonraker.server_address[1])
    with TestClient(create_app(str(config_path))) as client:
        response = client.get("/api/version")

    assert response.status_code == 200
    assert response.json() == {
        "server": "1.1.0",
        "api": "0.1",
        "text": "OctoPrint 1.1.0",
    }


def test_create_app_enabled_serves_dashboard(fake_moonraker, tmp_path):
    config_path = _write_config(tmp_path, True, fake_moonraker.server_address[1])
    with TestClient(create_app(str(config_path))) as client:
        response = client.get("/")

    assert response.status_code == 200
    assert "CFS slots" in response.text


def test_create_app_enabled_health(fake_moonraker, tmp_path):
    config_path = _write_config(tmp_path, True, fake_moonraker.server_address[1])
    with TestClient(create_app(str(config_path))) as client:
        response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json()["ok"] is True


def test_create_app_disabled_server_info_404(tmp_path):
    config_path = _write_config(tmp_path, False, 0)
    with TestClient(create_app(str(config_path))) as client:
        response = client.get("/server/info")

    assert response.status_code == 404


def test_accept_encoding_not_forwarded(fake_moonraker, tmp_path):
    config_path = _write_config(tmp_path, True, fake_moonraker.server_address[1])
    with TestClient(create_app(str(config_path))) as client:
        response = client.get("/server/info", headers={"Accept-Encoding": "gzip"})

    assert response.status_code == 200
    assert fake_moonraker.last_accept_encoding is None


def test_token_does_not_block_orca_api_paths(tmp_path, fake_moonraker):
    port = fake_moonraker.server_address[1]
    config_path = _write_config(tmp_path, True, port, token="secret")
    with TestClient(create_app(str(config_path))) as client:
        version = client.get("/api/version", headers={"X-Api-Key": "orca"})
        upload = client.post("/api/files/local", content=b"G28\n")
        spools = client.get("/api/spools")
        authed = client.get("/api/spools", headers={"Authorization": "Bearer secret"})

    assert version.status_code == 200
    assert version.json()["text"] == "OctoPrint 1.1.0"
    assert upload.status_code == 201
    assert spools.status_code == 401
    assert authed.status_code == 200


def test_token_still_guards_api_version_when_proxy_off(tmp_path):
    config_path = _write_config(tmp_path, False, 1, token="secret")
    with TestClient(create_app(str(config_path))) as client:
        assert client.get("/api/version").status_code == 401
