from fastapi.testclient import TestClient

from spoolsync.app import create_app

client = TestClient(create_app())


def test_health():
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json()["ok"] is True


def test_pages():
    for path in ["/", "/spools.html", "/presets.html", "/history.html", "/settings.html"]:
        res = client.get(path)
        assert res.status_code == 200
        assert "SpoolSync" in res.text
