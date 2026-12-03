from __future__ import annotations

from spoolsync import costs, inventory


def _setup(conn):
    presets = inventory.list_presets(conn)
    if not presets:
        from spoolsync.presets_seed import seed_presets
        seed_presets(conn)
        presets = inventory.list_presets(conn)
    a, b = presets[0], presets[1]
    inventory.update_preset(conn, a["id"], {"orca": {"cost_per_kg": 20}})
    sa = inventory.create_spool(conn, a["id"], colour_hex="#112233", colour_name="Navy")
    sb = inventory.create_spool(conn, b["id"], colour_hex="#FFFFFF", colour_name="White")
    conn.execute("INSERT INTO prints (filename, started_at, state) VALUES ('x.gcode', '2026-11-30T10:00:00Z', 'complete')")
    pid = conn.execute("SELECT max(id) FROM prints").fetchone()[0]
    inventory.apply_usage(conn, sa["id"], 50, "gcode", print_id=pid)
    inventory.apply_usage(conn, sb["id"], 10, "gcode", print_id=pid)
    return a, b, sa, sb, pid


def test_preset_price_and_unpriced(conn):
    _setup(conn)
    from spoolsync.api import _list_prints
    p = costs.add_costs(conn, {}, _list_prints(conn))[0]
    assert [u["cost"] for u in p["usage"]] == [1.0, None]
    assert p["cost"] == 1.0 and p["cost_complete"] is False


def test_default_and_colour_override(conn):
    a, b, sa, sb, _ = _setup(conn)
    inventory.set_colour_temps(conn, a["id"], [{"colour_hex": "#112233", "colour_name": "Navy",
                                                "orca": {"cost_per_kg": 30}}])
    from spoolsync.api import _list_prints
    cfg = {"spools": {"default_cost_per_kg": 15, "currency": "€"}}
    p = costs.add_costs(conn, cfg, _list_prints(conn))[0]
    assert [u["cost"] for u in p["usage"]] == [1.5, 0.15]
    assert p["cost"] == 1.65 and p["cost_complete"] is True
    m = costs.monthly(conn, cfg)
    assert m["currency"] == "€"
    assert m["months"][0]["cost"] == 1.65 and m["months"][0]["prints"] == 1
    assert m["months"][0]["grams"] == 60.0


def test_api_monthly(client):
    r = client.get("/api/costs/monthly")
    assert r.status_code == 200
    assert r.json()["currency"] == "£"
