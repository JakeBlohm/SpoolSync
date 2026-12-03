from __future__ import annotations

from types import SimpleNamespace

from spoolsync import inventory
from spoolsync.events import EventBus
from spoolsync.notify import Notifier


def _n(conn=None, cfg=None):
    bus = EventBus()
    return bus, Notifier(bus, conn, lambda: cfg or {})


def test_print_done_with_grams_and_cost(conn):
    from spoolsync.presets_seed import seed_presets
    seed_presets(conn)
    p = inventory.list_presets(conn)[0]
    inventory.update_preset(conn, p["id"], {"orca": {"cost_per_kg": 20}})
    sp = inventory.create_spool(conn, p["id"], colour_hex="#000000", colour_name="Black")
    conn.execute("INSERT INTO prints (filename, started_at, state) VALUES ('box.gcode', '2026-12-01T10:00:00Z', 'printing')")
    pid = conn.execute("SELECT max(id) FROM prints").fetchone()[0]
    inventory.apply_usage(conn, sp["id"], 40, "gcode", print_id=pid)
    bus, n = _n(conn)
    bus.publish("print_finished", {"print_id": pid, "filename": "sub/box.gcode", "state": "complete"})
    items = n.since(0)["items"]
    assert len(items) == 1
    assert items[0]["kind"] == "print_done" and items[0]["title"] == "Print done: box"
    assert "used 40 g (£0.80)" in items[0]["body"]


def test_failed_cancelled_and_settings(conn):
    bus, n = _n(conn, {"notify": {"print_failed": False}})
    bus.publish("print_finished", {"print_id": None, "filename": "a.gcode", "state": "error"})
    bus.publish("print_finished", {"print_id": None, "filename": "a.gcode", "state": "cancelled"})
    assert n.since(0)["items"] == []  # failed switched off, cancelled off by default
    bus2, n2 = _n(conn)
    bus2.publish("print_finished", {"print_id": None, "filename": "a.gcode", "state": "error"})
    assert n2.since(0)["items"][0]["kind"] == "print_failed"


def test_spool_low_links_spool(conn):
    from spoolsync.presets_seed import seed_presets
    seed_presets(conn)
    sp = inventory.create_spool(conn, inventory.list_presets(conn)[0]["id"], colour_hex="#FF0000", colour_name="Red")
    bus, n = _n(conn)
    bus.publish("spool_low", {"spool_id": sp["id"], "remaining_g": 88.4})
    item = n.since(0)["items"][0]
    assert item["url"] == f"/spools.html#spool-{sp['id']}" and "88 g left" in item["body"]


def test_paused_once_and_swap_stuck():
    _, n = _n()
    snap = lambda s: SimpleNamespace(state=s, connected=True, filename="x.gcode")
    n.tick(snap("printing"))
    n.tick(snap("paused"))
    n.tick(snap("paused"))
    assert [i["kind"] for i in n.since(0)["items"]] == ["paused"]
    th = {"state": "unloading", "slot": 1}
    n.tick(snap("printing"), th, now=0)
    n.tick(snap("printing"), th, now=100)
    assert len(n.since(0)["items"]) == 1
    n.tick(snap("printing"), th, now=200)
    n.tick(snap("printing"), th, now=300)
    kinds = [i["kind"] for i in n.since(0)["items"]]
    assert kinds == ["paused", "swap_stuck"]
    n.tick(snap("printing"), {"state": "loaded", "slot": 2}, now=310)
    n.tick(snap("printing"), th, now=320)
    assert len(n.since(0)["items"]) == 2


def test_cursor_and_boot():
    _, n = _n()
    n.add("test", "a")
    n.add("test", "b")
    assert [i["title"] for i in n.since(1, n.boot)["items"]] == ["b"]
    other = n.since(0, "oldboot")
    assert other["items"] == [] and other["boot"] == n.boot and other["last_id"] == 2


def test_api_test_and_poll(client):
    r = client.get("/api/notifications?after=-1").json()
    start = r["last_id"]
    assert client.post("/api/notifications/test").json()["sent"]
    r2 = client.get(f"/api/notifications?after={start}&boot={r['boot']}&wait=2").json()
    assert [i["kind"] for i in r2["items"]] == ["test"]
    s = client.get("/api/settings").json()
    assert s["notify"]["print_done"] is True
