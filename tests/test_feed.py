from __future__ import annotations

from spoolsync import inventory, storage
from spoolsync.feed import FeedStateMachine, FeedTracker, colour_distance, match_spools

# The owner's K2, 20 Nov 2026 (port 9999 feedState changes, seconds from start)
REAL = [(0, 0), (3.8, 11), (14.7, 12), (21.2, 13), (23.4, 14), (25.7, 0),            # unload
        (43.9, 1), (52.7, 2), (52.7, 3), (54.1, 0),                                  # load that didn't take
        (126.5, 1), (151.3, 2), (202.2, 3), (203.3, 0)]                              # real load


def run(samples, step=2.0):
    """Feed the machine as a 2 s poll would see it (state held between changes)."""
    m, events, i, t = FeedStateMachine(), [], 0, 0.0
    end = samples[-1][0] + 4
    state = samples[0][1]
    while t <= end:
        while i < len(samples) and samples[i][0] <= t:
            state = samples[i][1]
            i += 1
        e = m.update(state, t)
        if e:
            events.append((e, t))
        t += step
    return [e for e, _ in events]


def test_real_capture_events_at_2s_polling():
    assert run(REAL) == ["unload_started", "unload_done", "load_started", "load_failed",
                         "load_started", "load_done"]


def test_real_capture_events_sampled_exactly():
    m = FeedStateMachine()
    events = [m.update(s, t) for t, s in REAL]
    assert [e for e in events if e] == ["unload_started", "unload_done", "load_started", "load_failed",
                                        "load_started", "load_done"]


def test_colour_distance():
    assert colour_distance("#FFFFFF", "#ffffff") == 0
    assert colour_distance("#FFFFFF", "#F5F5F5") < 20
    assert colour_distance("#FFFFFF", "#000000") > 400


class FakeLink:
    def __init__(self):
        self.writes = []

    def set_external_material(self, spool, preset):
        self.writes.append(spool["id"])
        return {"ok": True}


def ext(type_="PLA", colour="#FFFFFF", vendor="Generic"):
    return {"boxsInfo": {"materialBoxs": [{"id": 0, "type": 1, "materials": [
        {"id": 0, "vendor": vendor, "type": type_, "color": "#0" + colour.lstrip("#").lower(),
         "name": vendor + " " + type_}]}]}}


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def drive(tracker, conn, clock, seq, extra=None):
    for t, s in seq:
        clock.t = t
        state = {"feedState": s}
        state.update(extra or ext())
        tracker.process(conn, state)


def test_ready_to_load_then_printer_load_marks_feeding(conn):
    white = inventory.create_spool(conn, 12, colour_hex="#FFFFFF")
    old = inventory.create_spool(conn, 12, colour_hex="#9EA7AE")
    storage.set_feeding(conn, old["id"])
    clock, link = Clock(), FakeLink()
    tr = FeedTracker(link=link, clock=clock)
    tr.set_pending(white["id"])

    drive(tr, conn, clock, REAL)

    # the unload un-fed the OLD spool, the successful load fed the new one
    assert storage._feeding_id(conn) == white["id"]
    assert tr.pending is None and "Loaded" in tr.last_event["message"]


def test_failed_load_keeps_waiting(conn):
    white = inventory.create_spool(conn, 12, colour_hex="#FFFFFF")
    clock = Clock()
    tr = FeedTracker(clock=clock)
    tr.set_pending(white["id"])
    drive(tr, conn, clock, [(0, 0), (43.9, 1), (52.7, 2), (52.7, 3), (54.1, 0)])
    assert tr.pending is not None and storage._feeding_id(conn) is None
    assert "didn't finish" in tr.last_event["message"]


def test_printer_unload_unfeeds_the_feeding_spool(conn):
    s = inventory.create_spool(conn, 12, colour_hex="#FFFFFF")
    storage.set_feeding(conn, s["id"])
    clock = Clock()
    tr = FeedTracker(clock=clock)
    drive(tr, conn, clock, [(0, 0), (3.8, 11), (14.7, 12), (25.7, 0)])
    assert storage._feeding_id(conn) is None
    assert "Unloaded" in tr.last_event["message"]


def test_printer_load_without_spoolsync_picks_the_one_matching_spool(conn):
    white = inventory.create_spool(conn, 12, colour_hex="#FFFFFF")      # Generic PLA white
    inventory.create_spool(conn, 3, colour_hex="#FFFFFF")                # PETG white - wrong material
    inventory.create_spool(conn, 12, colour_hex="#000000")               # PLA black - wrong colour
    clock = Clock()
    tr = FeedTracker(clock=clock)
    drive(tr, conn, clock, [(0, 0), (1, 1), (10, 2), (40, 0)], ext("PLA", "#FFFFFF"))
    assert storage._feeding_id(conn) == white["id"]
    assert "picked" in tr.last_event["message"] and tr.ask is None


def test_two_close_matches_ask_instead(conn):
    a = inventory.create_spool(conn, 12, colour_hex="#FFFFFF")
    b = inventory.create_spool(conn, 1, colour_hex="#FAFAFA")            # Sunlu PLA near-white
    clock = Clock()
    tr = FeedTracker(clock=clock)
    drive(tr, conn, clock, [(0, 0), (1, 1), (10, 2), (40, 0)], ext("PLA", "#FFFFFF"))
    assert storage._feeding_id(conn) is None
    assert tr.ask is not None and set(tr.ask["suggestions"][:2]) == {a["id"], b["id"]}


def test_setting_filament_on_the_printer_screen_picks_the_spool(conn):
    """Owner's test on 20 Nov: set the external filament to white PLA on the K2 screen."""
    white = inventory.create_spool(conn, 12, colour_hex="#FFFFFF")
    clock = Clock()
    tr = FeedTracker(clock=clock)
    clock.t = 0
    tr.process(conn, dict(ext("PLA", "#9EA7AE"), feedState=0))   # first sight: no change yet
    clock.t = 40
    tr.process(conn, dict(ext("PLA", "#FFFFFF"), feedState=0))   # changed on the screen
    assert storage._feeding_id(conn) == white["id"]


def test_our_own_write_is_not_treated_as_a_screen_change(conn):
    inventory.create_spool(conn, 12, colour_hex="#FFFFFF")
    clock = Clock()
    tr = FeedTracker(clock=clock)
    tr.process(conn, dict(ext("PLA", "#9EA7AE"), feedState=0))
    tr.our_write()
    clock.t = 5
    tr.process(conn, dict(ext("PLA", "#FFFFFF"), feedState=0))
    assert storage._feeding_id(conn) is None


def test_pending_expires(conn):
    s = inventory.create_spool(conn, 12, colour_hex="#FFFFFF")
    clock = Clock()
    tr = FeedTracker(clock=clock)
    tr.set_pending(s["id"])
    clock.t = 16 * 60
    assert "pending_expired" in tr.process(conn, None)
    assert tr.pending is None


def test_after_load_printer_filament_is_put_back_if_it_differs(conn):
    red = inventory.create_spool(conn, 12, colour_hex="#E53935")
    clock, link = Clock(), FakeLink()
    tr = FeedTracker(link=link, clock=clock)
    tr.set_pending(red["id"])
    drive(tr, conn, clock, [(0, 0), (1, 1), (10, 2), (40, 0)], ext("PLA", "#FFFFFF"))
    assert link.writes == [red["id"]]


def test_match_spools_order(conn):
    inventory.create_spool(conn, 12, colour_hex="#000000")
    w = inventory.create_spool(conn, 12, colour_hex="#FEFEFE")
    found = match_spools(conn, {"type": "PLA", "colour_hex": "#FFFFFF"})
    assert found[0]["id"] == w["id"]


def test_load_api_waits_for_the_printer_when_detection_is_on(client):
    tr = FeedTracker()
    client.app.state.feed = tr
    spool = client.post("/api/spools", json={"preset_id": 12, "colour_hex": "#FFFFFF", "remaining_g": 900}).json()
    r = client.post(f"/api/spools/{spool['id']}/load").json()
    assert r["status"] == "loaded" and r["pending"] is True
    assert r["spool"]["place"]["feeding"] is False
    f = client.get("/api/feed").json()
    assert f["enabled"] and f["pending"]["spool"]["id"] == spool["id"]
    assert client.delete("/api/feed/pending").json()["ok"]
    r = client.post(f"/api/spools/{spool['id']}/load", json={"loaded_on_printer": True}).json()
    assert r["spool"]["place"]["feeding"] is True and "pending" not in r


def test_feed_off_without_link(client):
    assert client.get("/api/feed").json() == {"enabled": False}


def test_color_match_is_saved_on_the_running_print(conn):
    import json
    from spoolsync.events import EventBus
    from spoolsync.usage import UsageEngine

    engine = UsageEngine(conn, EventBus())
    print_id = engine.start("Jess/120 Pen Holder/120 Pen box handles.gcode", "", {}, 0.0)
    tr = FeedTracker(clock=Clock(), engine=engine)
    real = {"feedState": 0, "boxsInfo": {"materialBoxs": [], "colorMatch": [
        {"id": "T1A", "boxId": 1, "materialId": 0}, {"id": "T1B", "boxId": 1, "materialId": 1}]}}
    tr.process(conn, real)
    meta = json.loads(conn.execute("SELECT box_meta FROM prints WHERE id = ?", (print_id,)).fetchone()[0])
    assert meta["color_match"][1] == {"id": "T1B", "boxId": 1, "materialId": 1}


def test_already_loaded_skips_the_wait(client):
    spool = client.post("/api/spools", json={"preset_id": 1}).json()
    from spoolsync.feed import FeedTracker

    client.app.state.feed = FeedTracker(bus=client.app.state.bus)   # as with a real printer link
    client.post(f"/api/spools/{spool['id']}/load", json={})
    assert client.get("/api/feed").json()["pending"]["spool_id"] == spool["id"]
    client.post(f"/api/spools/{spool['id']}/load", json={"loaded_on_printer": True})
    assert client.get("/api/feed").json()["pending"] is None
    assert client.get(f"/api/spools/{spool['id']}").json()["place"]["feeding"]


# INVENTED FIXTURE - replace with real data (no CFS capture yet; shape per ha_creality_ws:
# CFS units are type 0 boxes, four materials each, external holder is type 1)
def cfs_state(colours, type_="PLA", printer_state=0, names=None):
    """names: {slot index: (name, vendor)} the printer shows (default 'x' / 'Generic')."""
    names = names or {}
    boxes = [{"id": 0, "type": 1, "materials": [{"id": 0, "type": "PLA", "color": "#0ffffff"}]}]
    boxes.append({"id": 1, "type": 0, "materials": [
        {"id": i, "type": type_, "color": "#0" + c.lstrip("#").lower(),
         "name": names.get(i, ("x", "Generic"))[0], "vendor": names.get(i, ("x", "Generic"))[1]}
        for i, c in enumerate(colours)]})
    return {"state": printer_state, "boxsInfo": {"materialBoxs": boxes}}


class CfsLink(FakeLink):
    def __init__(self):
        super().__init__()
        self.cfs = []

    def set_cfs_material(self, slot_no, spool, preset):
        self.cfs.append((slot_no, spool["id"]))
        return {"ok": True}


def _put_in_slot(conn, slot_no, spool_id):
    with conn:
        conn.execute("INSERT OR IGNORE INTO slots (printer_id, slot_no) VALUES (1, ?)", (slot_no,))
        conn.execute("UPDATE slots SET spool_id = ? WHERE printer_id = 1 AND slot_no = ?", (spool_id, slot_no))


def test_cfs_slot_colours_are_pushed_to_the_printer(conn):
    red = inventory.create_spool(conn, 12, colour_hex="#E53935")
    white = inventory.create_spool(conn, 12, colour_hex="#FFFFFF")
    _put_in_slot(conn, 1, red["id"])
    _put_in_slot(conn, 2, white["id"])
    clock, link = Clock(), CfsLink()
    tr = FeedTracker(link=link, clock=clock)
    shown = lambda spool: (spool["label"][:40], spool.get("brand") or "Generic")  # noqa: E731
    names = {0: shown(red), 1: shown(white)}
    tr.process(conn, cfs_state(["#FFFFFF", "#FFFFFF", "#000000", "#000000"], names=names))
    assert link.cfs == [(1, red["id"])]            # 1B already shows white
    assert tr.status_brief()["cfs_sync"]["1"]["ok"] is True
    # printer still shows the old colour: not re-sent straight away...
    clock.t = 60
    tr.process(conn, cfs_state(["#FFFFFF"] * 4, names=names))
    assert len(link.cfs) == 1
    # ...but tried again after a while
    clock.t = 6 * 60
    tr.process(conn, cfs_state(["#FFFFFF"] * 4, names=names))
    assert len(link.cfs) == 2
    # once the printer shows it, nothing more is sent
    clock.t = 20 * 60
    tr.process(conn, cfs_state(["#E53935", "#FFFFFF", "#000000", "#000000"], names=names))
    assert len(link.cfs) == 2


def test_tagged_slot_is_left_alone(conn):
    """Real, 14 Dec: writing name/brand onto a slot whose tag the K2 read (state 2) made the K2 drop
    the tag reading (rfid '0', state 1, editStatus 1), so it looked as if the CFS couldn't read tags.
    A tagged slot keeps the tag's 'Generic PLA'; an untagged one still gets SpoolSync's name."""
    red = inventory.create_spool(conn, 12, colour_hex="#FD404B")
    blue = inventory.create_spool(conn, 12, colour_hex="#1E88E5")
    _put_in_slot(conn, 3, red["id"])
    _put_in_slot(conn, 4, blue["id"])
    link = CfsLink()
    tr = FeedTracker(link=link, clock=Clock())
    st = cfs_state(["#FFFFFF", "#FFFFFF", "#FD404B", "#1E88E5"],
                   names={2: ("Generic PLA", "Generic"), 3: ("Generic PLA", "Generic")})
    mats = st["boxsInfo"]["materialBoxs"][1]["materials"]
    mats[2].update(rfid="101001", state=2)
    mats[3].update(rfid="0", state=1)
    tr.process(conn, st)
    assert link.cfs == [(4, blue["id"])]


def test_empty_slot_is_not_written(conn):
    """Real, 18 Dec: pulling a spool made SpoolSync write it into the now-empty slot before the
    watcher cleared it ("printer didn't confirm the new filament")."""
    red = inventory.create_spool(conn, 12, colour_hex="#FD404B")
    _put_in_slot(conn, 1, red["id"])
    link = CfsLink()
    tr = FeedTracker(link=link, clock=Clock())
    st = cfs_state(["#FFFFFF"] * 4)
    st["boxsInfo"]["materialBoxs"][1]["materials"][0].update(type="", color="", name="", vendor="",
                                                             rfid="", state=0)
    tr.process(conn, st)
    assert link.cfs == []


def test_cfs_colours_are_not_pushed_while_printing(conn):
    red = inventory.create_spool(conn, 12, colour_hex="#E53935")
    _put_in_slot(conn, 1, red["id"])
    clock, link = Clock(), CfsLink()
    tr = FeedTracker(link=link, clock=clock)
    tr.process(conn, cfs_state(["#FFFFFF"] * 4, printer_state=1))
    assert link.cfs == []

    class Engine:
        active = {"print_id": 1}
    tr = FeedTracker(link=link, clock=clock, engine=Engine())
    tr.process(conn, cfs_state(["#FFFFFF"] * 4))
    assert link.cfs == []


def test_toolhead_slot_and_load_state_are_published(conn):
    """Dashboard: the slot feeding the nozzle updates live, with Loading / Unloading (Jake, 30 Nov)."""
    from spoolsync.events import EventBus

    bus = EventBus()
    seen = []
    bus.subscribe(lambda name, data: seen.append((name, data)))
    clock = Clock()
    tr = FeedTracker(bus=bus, link=None, clock=clock)
    st = cfs_state(["#FFFFFF", "#000000", "#E53935", "#1E88E5"])
    st["boxsInfo"]["materialBoxs"][1]["materials"][1]["selected"] = 1
    tr.process(conn, dict(st, feedState=0))
    assert tr.toolhead() == {"slot": 2, "state": "loaded"} and seen
    n = len(seen)
    tr.process(conn, dict(st, feedState=0))
    assert len(seen) == n                                   # nothing changed: no event
    clock.t = 5
    tr.process(conn, dict(st, feedState=11))                # unloading starts
    assert tr.toolhead() == {"slot": 2, "state": "unloading"} and len(seen) == n + 1
    assert seen[-1][1]["toolhead"]["state"] == "unloading"


def test_toolhead_keeps_slot_and_shows_unknown_feed_states(conn):
    """Loading / Unloading never showed for a CFS slot (Jake, 30 Nov): the K2 may stop naming
    the slot while it moves, and CFS moves may use feedState values we haven't captured."""
    clock = Clock()
    tr = FeedTracker(link=None, clock=clock)
    st = cfs_state(["#FFFFFF", "#000000", "#E53935", "#1E88E5"])
    st["boxsInfo"]["materialBoxs"][1]["materials"][2]["selected"] = 1
    tr.process(conn, dict(st, feedState=0))
    assert tr.toolhead() == {"slot": 3, "state": "loaded"}
    st["boxsInfo"]["materialBoxs"][1]["materials"][2]["selected"] = 0
    clock.t = 3
    tr.process(conn, dict(st, feedState=11))                # unloading, no slot named
    assert tr.toolhead() == {"slot": 3, "state": "unloading"}
    clock.t = 30
    tr.process(conn, dict(st, feedState=0))
    assert tr.toolhead() == {"slot": None, "state": None}
    tr.process(conn, dict(st, feedState=7))                 # a value we haven't seen
    assert tr.toolhead() == {"slot": 3, "state": "changing"}
    assert tr.status_brief()["toolhead"]["state"] == "changing"


def test_cfs_swap_shows_unloading_then_loading(conn):
    """A CFS colour change as the K2 reported it (Jake's cfswatch log, 30 Nov): feedState stays 0;
    materialDetector1 -> 1, old slot deselected, materialDetector1 -> 0, new slot selected."""
    clock = Clock()
    tr = FeedTracker(link=None, clock=clock)
    st = cfs_state(["#FFFFFF", "#BAC4C4", "#E53935", "#090909"])
    mats = st["boxsInfo"]["materialBoxs"][1]["materials"]
    mats[1]["selected"] = 1
    tr.process(conn, dict(st, feedState=0, materialDetector1=0, state=1))
    assert tr.toolhead() == {"slot": 2, "state": "loaded"}
    clock.t = 1
    tr.process(conn, dict(st, feedState=0, materialDetector1=1, state=1))
    assert tr.toolhead() == {"slot": 2, "state": "unloading"}
    mats[1]["selected"] = 0
    clock.t = 11
    tr.process(conn, dict(st, feedState=0, materialDetector1=1, state=1))
    assert tr.toolhead() == {"slot": 2, "state": "unloading"}
    clock.t = 24
    tr.process(conn, dict(st, feedState=0, materialDetector1=0, state=1))
    assert tr.toolhead() == {"slot": None, "state": "loading"}
    assert tr.status_brief()["toolhead"]["state"] == "loading"
    mats[3]["selected"] = 1
    clock.t = 33
    tr.process(conn, dict(st, feedState=0, materialDetector1=0, state=1))
    assert tr.toolhead() == {"slot": 4, "state": "purging"}  # no Moonraker position: short fixed purge
    clock.t = 33 + 46
    tr.process(conn, dict(st, feedState=0, materialDetector1=0, state=1))
    assert tr.toolhead() == {"slot": 4, "state": "loaded"}
    # no slot named for long after a swap: stop saying loading
    mats[3]["selected"] = 0
    clock.t = 40
    tr.process(conn, dict(st, feedState=0, materialDetector1=0, state=1))
    clock.t = 200
    tr.process(conn, dict(st, feedState=0, materialDetector1=0, state=1))
    assert tr.toolhead() == {"slot": None, "state": None}


def test_end_of_print_unload_does_not_stick(conn):
    """Dashboard stuck on 'Unloading' black after a print ended (Jake, 30 Nov): the K2 unloads
    at the end and materialDetector1 stays 1, so a flag on for longer than a swap is ignored."""
    clock = Clock()
    tr = FeedTracker(link=None, clock=clock)
    st = cfs_state(["#FFFFFF", "#BAC4C4", "#E53935", "#090909"])
    mats = st["boxsInfo"]["materialBoxs"][1]["materials"]
    mats[3]["selected"] = 1
    tr.process(conn, dict(st, feedState=0, materialDetector1=0, state=1))
    clock.t = 1
    tr.process(conn, dict(st, feedState=0, materialDetector1=1, state=4))
    assert tr.toolhead() == {"slot": 4, "state": "unloading"}
    mats[3]["selected"] = 0
    clock.t = 15
    tr.process(conn, dict(st, feedState=0, materialDetector1=1, state=4))
    assert tr.toolhead() == {"slot": 4, "state": "unloading"}
    clock.t = 120
    events = tr.process(conn, dict(st, feedState=0, materialDetector1=1, state=0))
    assert tr.toolhead() == {"slot": None, "state": None}
    assert "toolhead_changed" in events                     # open pages hear it


def test_purge_shows_until_the_print_moves_on(conn):
    """'Loaded' showed while the K2 was still purging (Jake, 1 Dec): after the new slot is named,
    keep Purging until Moonraker's file position moves again (the gcode waits for the change)."""
    clock = Clock()
    tr = FeedTracker(link=None, clock=clock)
    st = cfs_state(["#FFFFFF", "#BAC4C4", "#E53935", "#090909"])
    mats = st["boxsInfo"]["materialBoxs"][1]["materials"]
    mats[1]["selected"] = 1
    tr.file_position = 1000
    tr.process(conn, dict(st, feedState=0, materialDetector1=0, state=1))
    clock.t = 1
    tr.file_position = 1500
    tr.process(conn, dict(st, feedState=0, materialDetector1=1, state=1))
    mats[1]["selected"] = 0
    clock.t = 12
    tr.process(conn, dict(st, feedState=0, materialDetector1=0, state=1))
    assert tr.toolhead()["state"] == "loading"
    mats[3]["selected"] = 1
    clock.t = 22
    events = tr.process(conn, dict(st, feedState=0, materialDetector1=0, state=1))
    assert tr.toolhead() == {"slot": 4, "state": "purging"} and "toolhead_changed" in events
    for t in (40, 80, 120):                                    # still purging, file not moving
        clock.t = t
        tr.process(conn, dict(st, feedState=0, materialDetector1=0, state=1))
        assert tr.toolhead() == {"slot": 4, "state": "purging"}
    clock.t = 124
    tr.file_position = 1530                                    # printing again
    events = tr.process(conn, dict(st, feedState=0, materialDetector1=0, state=1))
    assert tr.toolhead() == {"slot": 4, "state": "loaded"} and "toolhead_changed" in events
