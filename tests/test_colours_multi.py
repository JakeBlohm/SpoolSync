"""Multi-colour filament: two-tone, gradient, multi/rainbow."""
from __future__ import annotations

import pytest

from spoolsync import db, inventory


def test_spool_two_tone_round_trip(client):
    pid = client.get("/api/presets").json()[0]["id"]
    r = client.post("/api/spools", json={"preset_id": pid, "colour_hex": "#000000", "colour_name": "Black Gold",
                                         "colour_style": "dual", "colour_hexes": ["#000000", "#c9a227"]})
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["colour_style"] == "dual" and s["colours"] == ["#000000", "#C9A227"]
    # a new main colour keeps the second
    s = client.patch(f"/api/spools/{s['id']}", json={"colour_hex": "#111111"}).json()
    assert s["colours"] == ["#111111", "#C9A227"]
    # back to solid drops the list
    s = client.patch(f"/api/spools/{s['id']}", json={"colour_style": "", "colour_hexes": []}).json()
    assert s["colour_style"] == "" and s["colours"] == ["#111111"]
    clone = client.post(f"/api/spools/{s['id']}/clone").json()
    assert clone["colour_style"] == ""


def test_style_validation(client):
    pid = client.get("/api/presets").json()[0]["id"]
    bad = [{"colour_style": "dual", "colour_hexes": ["#000000"]},            # needs 2 colours
           {"colour_style": "plaid", "colour_hexes": []},
           {"colour_style": "gradient", "colour_hexes": ["#000000", "nope"]},
           {"colour_style": "multi", "colour_hexes": ["#000000"] * 7}]
    for extra in bad:
        r = client.post("/api/spools", json={"preset_id": pid, "colour_hex": "#000000", **extra})
        assert r.status_code == 400, extra
    ok = client.post("/api/spools", json={"preset_id": pid, "colour_hex": "#ff0000", "colour_style": "multi"})
    assert ok.status_code == 201 and ok.json()["colour_style"] == "multi"
    clone = client.post(f"/api/spools/{ok.json()['id']}/clone").json()
    assert clone["colour_style"] == "multi"


def test_old_rainbow_finish_becomes_multi_style(tmp_path):
    import sqlite3
    conn = sqlite3.connect(tmp_path / "x.db")
    conn.row_factory = sqlite3.Row
    # migrate up to just before the multi-colour migration, add an old-style rainbow spool
    conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER)")
    target = next(i for i, m in enumerate(db.MIGRATIONS) if "ADD COLUMN colour_style" in m)
    for i, script in enumerate(db.MIGRATIONS[:target], start=1):
        conn.executescript(script)
        conn.execute("INSERT INTO schema_version (version) VALUES (?)", (i,))
    from spoolsync.presets_seed import seed_presets
    seed_presets(conn)
    pid = inventory.list_presets(conn)[0]["id"]
    conn.execute("INSERT INTO spools (preset_id, colour_hex, colour_name, remaining_g, initial_g, created_at, finish) "
                 "VALUES (?, '#FF0000', 'Party', 500, 1000, '2026-01-01', 'rainbow')", (pid,))
    conn.commit()
    db.migrate(conn)
    s = inventory.list_spools(conn)[0]
    assert s["colour_style"] == "multi" and s["finish"] != "rainbow"


def test_user_colour_keeps_style(client):
    pid = client.get("/api/presets").json()[0]["id"]
    r = client.post(f"/api/presets/{pid}/colours", json={"name": "Sunset", "hex": "#ff7700", "style": "gradient",
                                                         "hexes": ["#ff7700", "#8800ff"]})
    assert r.status_code == 201, r.text
    colours = client.get(f"/api/presets/{pid}/colours").json()["user"]
    sunset = next(c for c in colours if c["name"] == "Sunset")
    assert sunset["style"] == "gradient" and sunset["hexes"] == ["#FF7700", "#8800FF"]


def test_guessed_style_from_name(conn):
    pid = inventory.list_presets(conn)[0]["id"]
    s = inventory.create_spool(conn, pid, colour_hex="#FF0000", colour_name="Rainbow Mix")
    assert s["colour_style"] == "multi"
