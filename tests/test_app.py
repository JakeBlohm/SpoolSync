from __future__ import annotations

import sqlite3
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from spoolsync.app import create_app, get_conn
from spoolsync.demo import seed_demo
from spoolsync.events import EventBus


def test_demo_spools_exist(demo_client):
    db_path = demo_client.app.state.db_path
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute("SELECT id FROM spools ORDER BY id").fetchall()
    finally:
        conn.close()

    assert [row[0] for row in rows] == [100, 101, 102, 103, 104]


def test_websocket_sends_hello_first(demo_client):
    with demo_client.websocket_connect("/ws") as ws:
        message = ws.receive_json()

    # the build lets a page left open across an update reload itself (Live showed "undefined")
    from spoolsync.app import SERVER_BUILD
    assert message == {"type": "hello", "build": SERVER_BUILD}


def test_token_config_still_allows_health(tmp_path):
    cfg = {
        "demo": False,
        "database": {"path": str(tmp_path / "app.db")},
        "printer": {"adapter": "fake", "poll_seconds": 3600},
        "spools": {"archive_at_g": 50},
        "api": {"token": "secret"},
    }
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(yaml.dump(cfg))

    app = create_app(str(cfg_path))
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200


def test_get_conn_yields_valid_connection(tmp_path):
    from spoolsync import db

    db_path = tmp_path / "getconn.db"
    db.connect(db_path)

    fake_request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(db_path=str(db_path))))
    gen = get_conn(fake_request)
    conn = next(gen)
    try:
        assert isinstance(conn, sqlite3.Connection)
        row = conn.execute("SELECT 1").fetchone()
        assert row[0] == 1
    finally:
        try:
            next(gen)
        except StopIteration:
            pass


def test_seed_demo_creates_spools(conn):
    bus = EventBus()
    seed_demo(conn, bus)

    rows = conn.execute("SELECT id FROM spools ORDER BY id").fetchall()
    assert [row[0] for row in rows] == [100, 101, 102, 103, 104]

    # Calling again should not duplicate
    seed_demo(conn, bus)
    rows = conn.execute("SELECT id FROM spools ORDER BY id").fetchall()
    assert [row[0] for row in rows] == [100, 101, 102, 103, 104]


def _make_ws_app(tmp_path, token):
    cfg = {
        "demo": False,
        "database": {"path": str(tmp_path / "ws.db")},
        "printer": {"adapter": "fake", "poll_seconds": 3600},
        "spools": {"archive_at_g": 50},
        "api": {"token": token},
    }
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(yaml.dump(cfg))
    return create_app(str(cfg_path))


def test_websocket_without_token_configured(tmp_path):
    app = _make_ws_app(tmp_path, "")
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            assert ws.receive_json() ["type"] == "hello"


def test_websocket_requires_token_when_configured(tmp_path):
    app = _make_ws_app(tmp_path, "secret")
    with TestClient(app) as client:
        with pytest.raises(WebSocketDisconnect) as excinfo:
            with client.websocket_connect("/ws"):
                pass
    assert excinfo.value.code == 1008


def test_websocket_accepts_correct_token(tmp_path):
    app = _make_ws_app(tmp_path, "secret")
    with TestClient(app) as client:
        with client.websocket_connect("/ws?token=secret") as ws:
            assert ws.receive_json() ["type"] == "hello"
