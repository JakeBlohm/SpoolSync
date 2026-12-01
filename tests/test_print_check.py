"""Print dialog: the file's own filaments vs what's loaded in the CFS (Jake, 30 Nov)."""
from __future__ import annotations

from spoolsync import usage
from spoolsync.files import LocalFiles
from spoolsync.library import ArchivingFiles

GCODE = """; HEADER_BLOCK_START
; HEADER_BLOCK_END
G28
; filament used [g] = 10.00, 0.00, 5.00
; filament_type = PLA;PLA;PLA
; filament_colour = #000000;#00FF00;#FFFFFF
; filament_settings_id = "SS - Black PLA · Sunlu";"x";"SS - White PLA · Sunlu"
"""


def _setup(client, tmp_path):
    (tmp_path / "gcodes").mkdir(exist_ok=True)
    (tmp_path / "gcodes" / "two.gcode").write_text(GCODE)
    client.app.state.files = ArchivingFiles(LocalFiles(tmp_path / "gcodes"), tmp_path / "lib")


def _cfs_state(colours):
    # INVENTED FIXTURE - replace with real data (CFS box shape per ha_creality_ws)
    return {"boxsInfo": {"materialBoxs": [{"id": 1, "type": 0, "materials": [
        {"id": i, "type": "PLA", "vendor": "Sunlu", "color": "#0" + c.lstrip("#").lower(), "state": 1}
        for i, c in enumerate(colours)]}]}}


class Link:
    def __init__(self, state):
        self._state = state

    def state(self, max_age=20.0):
        return self._state


def test_print_check_matches_the_files_colours_to_what_the_k2_has_loaded(client, tmp_path):
    _setup(client, tmp_path)
    # the K2 has white in 1A and black in 1C
    client.app.state.creality = Link(_cfs_state(["#FFFFFF", "#FF0000", "#000000", "#0000FF"]))
    r = client.get("/api/files/print-check", params={"path": "two.gcode"}).json()
    assert r["source"] == "printer"
    rows = {f["index"]: f for f in r["filaments"]}
    assert set(rows) == {0, 2}                         # filament 2 isn't used
    assert rows[0]["slot_no"] == 3 and rows[0]["match"]
    assert rows[2]["slot_no"] == 1 and rows[2]["match"]
    assert [s["label"] for s in r["slots"]] == ["1A", "1B", "1C", "1D"]


def test_print_check_warns_when_nothing_loaded_matches(client, tmp_path):
    _setup(client, tmp_path)
    client.app.state.creality = Link(_cfs_state(["#FF0000", "#0000FF", "#00FFFF", "#FF00FF"]))
    r = client.get("/api/files/print-check", params={"path": "two.gcode"}).json()
    assert not any(f["match"] for f in r["filaments"])


def test_confirmed_slots_are_used_for_the_print(conn):
    usage.plan_mapping("two.gcode", {0: 3, 2: 1})
    assert usage.planned_mapping("two.gcode", 3) == {0: 3, 2: 1}
    assert usage.planned_mapping("other.gcode", 3) is None
    assert usage.planned_mapping("two.gcode", 2) is None   # a different file now: ignore


def test_print_sends_the_chosen_slots(client, tmp_path, monkeypatch):
    _setup(client, tmp_path)
    seen = {}
    monkeypatch.setattr(usage, "plan_mapping", lambda path, slots: seen.update(path=path, slots=slots))
    monkeypatch.setattr(client.app.state.files, "print", lambda path: None)
    r = client.post("/api/files/print", json={"path": "two.gcode", "slots": {"0": 3, "2": 1}})
    assert r.status_code == 200
    assert seen == {"path": "two.gcode", "slots": {0: 3, 2: 1}}


def test_dashboard_slots_flag_the_one_feeding_the_nozzle(client):
    from spoolsync.creality_link import selected_slot

    state = _cfs_state(["#FFFFFF", "#FF0000", "#000000", "#0000FF"])
    state["boxsInfo"]["materialBoxs"][0]["materials"][2]["selected"] = 1
    assert selected_slot(state) == 3
    client.app.state.creality = Link(state)
    slots = {s["slot_no"]: s for s in client.get("/api/slots").json()}
    assert slots[0]["in_toolhead"] is False
    client.app.state.creality = Link({"boxsInfo": {"materialBoxs": [
        {"id": 0, "type": 1, "materials": [{"id": 0, "type": "PLA", "color": "#0ffffff", "selected": 1}]}]}})
    assert selected_slot(client.app.state.creality.state()) == 0
    assert {s["slot_no"]: s for s in client.get("/api/slots").json()}[0]["in_toolhead"] is True


def test_print_sends_the_colour_mapping_to_the_k2(client, tmp_path, monkeypatch):
    """Print from SpoolSync came out all one colour (Jake, 1 Dec): a Moonraker print/start has no
    slot mapping. With the Creality link, start it like Creality Print: colorMatch keyed by gcode
    tool (T1A = filament 1, T1C = filament 3) with the chosen slot's box/material, then
    multiColorPrint, both with the K2's full gcode path."""
    from spoolsync.creality_link import CrealityLink

    _setup(client, tmp_path)
    monkeypatch.setattr(usage, "plan_mapping", lambda path, slots: None)
    monkeypatch.setattr(client.app.state.files, "print", lambda path: (_ for _ in ()).throw(AssertionError("moonraker start")))
    sent = []
    link = CrealityLink("k2")
    monkeypatch.setattr(link, "state", lambda max_age=20.0: _cfs_state(["#FFFFFF", "#FF0000", "#000000", "#0000FF"]))
    monkeypatch.setattr(link, "_exchange", lambda msgs, wait_for, seconds: sent.extend(msgs) or {})
    client.app.state.creality = link
    r = client.post("/api/files/print", json={"path": "two.gcode", "slots": {"0": 3, "2": 1}})
    assert r.status_code == 200, r.text
    assert sent[0] == {"method": "set", "params": {"colorMatch": {
        "path": "/mnt/UDISK/printer_data/gcodes/two.gcode",
        "list": [{"id": "T1A", "type": "PLA", "color": "#0000000", "boxId": 1, "materialId": 2},
                 {"id": "T1C", "type": "PLA", "color": "#0ffffff", "boxId": 1, "materialId": 0}]}}}
    assert sent[1] == {"method": "set", "params": {"multiColorPrint": {
        "gcode": "/mnt/UDISK/printer_data/gcodes/two.gcode", "enableSelfTest": 0}}}
    # a slot the printer doesn't report: refuse rather than print in the wrong colours
    r = client.post("/api/files/print", json={"path": "two.gcode", "slots": {"0": 9}})
    assert r.status_code == 409
