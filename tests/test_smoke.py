def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200


def test_pages(client):
    for path in ["/", "/spools.html", "/presets.html", "/history.html", "/settings.html"]:
        res = client.get(path)
        assert res.status_code == 200
        assert "SpoolSync" in res.text
