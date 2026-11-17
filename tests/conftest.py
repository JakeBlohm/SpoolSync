from __future__ import annotations

import socket

import pytest

from spoolsync import db
from spoolsync.presets_seed import seed_presets


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    original_connect = socket.socket.connect

    def guarded_connect(self, address):
        if isinstance(address, tuple) and address:
            host = address[0]
            if isinstance(host, str) and host not in ("127.0.0.1", "localhost", "::1"):
                raise RuntimeError("network access blocked")
        return original_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)


@pytest.fixture
def conn(tmp_path):
    path = tmp_path / "t.db"
    connection = db.connect(path)
    db.migrate(connection)
    seed_presets(connection)
    yield connection
    connection.close()
