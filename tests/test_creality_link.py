from __future__ import annotations

import json

import pytest

from spoolsync import creality_link as cl


def real_box():
    """Shape captured from the owner's K2 on 19 Nov 2026 (no CFS, external holder only)."""
    return {"same_material": [], "enable": 1, "materialBoxs": [{
        "id": 0, "state": 0, "type": 1, "materials": [{
            "id": 0, "vendor": "Generic", "type": "PLA", "color": "#09ea7ae", "name": "Generic PLA",
            "minTemp": 190, "maxTemp": 240, "selected": 0, "pressure": 0.04, "percent": 100,
            "editStatus": 1, "rfid": "00001", "state": 1}]}]}


class FakePrinter:
    """Answers like the K2: boxsInfo only when asked; modifyMaterial merges into the slot."""

    def __init__(self, apply_writes=True):
        self.box = real_box()
        self.sent: list[dict] = []
        self.apply_writes = apply_writes

    def connect(self, uri, timeout):
        printer = self

        class WS:
            def __init__(self):
                self.queue = []

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def send(self, raw):
                msg = json.loads(raw)
                printer.sent.append(msg)
                params = msg.get("params", {})
                if msg["method"] == "get" and "ReqPrinterPara" in params:
                    self.queue.append(json.dumps({"cfsConnect": 0, "lightSw": 0, "model": "F021"}))
                if msg["method"] == "get" and "boxsInfo" in params:
                    self.queue.append(json.dumps({"boxsInfo": printer.box}))
                if msg["method"] == "set" and "modifyMaterial" in params and printer.apply_writes:
                    p = params["modifyMaterial"]
                    for box in printer.box["materialBoxs"]:
                        if box["id"] == p["boxId"]:
                            for mat in box["materials"]:
                                if mat["id"] == p["id"]:
                                    mat.update({k: v for k, v in p.items() if k not in ("boxId", "id")})

            def recv(self, timeout=None):
                if not self.queue:
                    raise TimeoutError
                return self.queue.pop(0)

        return WS()


def test_colour_conversions():
    assert cl.from_creality_colour("#09ea7ae") == "#9EA7AE"
    assert cl.from_creality_colour("9ea7ae") == "#9EA7AE"
    assert cl.from_creality_colour("-1") == ""
    assert cl.to_creality_colour("#9EA7AE") == "#09ea7ae"
    with pytest.raises(ValueError):
        cl.to_creality_colour("#12")


def test_creality_type():
    assert cl.creality_type("PLA+") == "PLA"
    assert cl.creality_type("Silk PLA") == "PLA"
    assert cl.creality_type("tpu") == "TPU"
    assert cl.creality_type("PETG") == "PETG"


def test_external_material_from_real_capture():
    ext = cl.external_material({"boxsInfo": real_box()})
    assert ext["type"] == "PLA" and ext["vendor"] == "Generic"
    assert ext["colour_hex"] == "#9EA7AE" and ext["selected"] is False
    assert ext["box_id"] == 0 and ext["slot_id"] == 0
    assert cl.external_material({}) is None


def test_payload_sends_only_what_we_set():
    spool = {"material": "PLA+", "label": "Sunlu PLA+ Black", "brand": "Sunlu", "colour_hex": "#111111"}
    payload = cl.material_payload(spool, {"nozzle_temp": 215}, 0, 0)
    assert payload == {"boxId": 0, "id": 0, "type": "PLA", "name": "Sunlu PLA+ Black", "vendor": "Sunlu",
                       "color": "#0111111", "minTemp": 195, "maxTemp": 235}
    assert "rfid" not in payload   # an empty rfid would wipe the printer's tag link


def test_fetch_and_external():
    printer = FakePrinter()
    link = cl.CrealityLink("10.0.0.9", connect=printer.connect, timeout=0.5)
    ext = link.external()
    assert ext["name"] == "Generic PLA"
    assert {"method": "get", "params": {"boxsInfo": 1}} in printer.sent


def test_set_external_material_writes_and_confirms():
    printer = FakePrinter()
    link = cl.CrealityLink("10.0.0.9", connect=printer.connect, timeout=0.5)
    spool = {"material": "TPU", "label": "Sunlu TPU 95A Red", "brand": "Sunlu", "colour_hex": "#FF0000"}
    result = link.set_external_material(spool, {"nozzle_temp": 220})
    assert result["ok"] is True
    writes = [m for m in printer.sent if m["method"] == "set"]
    assert writes[0]["params"]["modifyMaterial"]["type"] == "TPU"
    assert result["printer_reports"]["colour_hex"] == "#FF0000"


def test_set_reports_when_printer_ignores_write():
    printer = FakePrinter(apply_writes=False)
    link = cl.CrealityLink("10.0.0.9", connect=printer.connect, timeout=0.5)
    result = link.set_external_material({"material": "PETG", "colour_hex": "#00FF00"}, None)
    assert result["ok"] is False and "didn't confirm" in result["message"]


def test_unreachable_printer():
    def refuse(uri, timeout):
        raise OSError("connection refused")

    link = cl.CrealityLink("10.0.0.9", connect=refuse, timeout=0.5)
    assert link.fetch() is None and link.external() is None
    assert link.set_external_material({"material": "PLA", "colour_hex": "#FFFFFF"}, None)["ok"] is False


def test_load_route_writes_printer_material(client):
    printer = FakePrinter()
    client.app.state.creality = cl.CrealityLink("10.0.0.9", connect=printer.connect, timeout=0.5)
    spool = client.post("/api/spools", json={"preset_id": 5, "colour_hex": "#FF0000", "remaining_g": 500}).json()
    import time

    t0 = time.monotonic()
    r = client.post(f"/api/spools/{spool['id']}/load").json()
    assert r["status"] == "loaded" and r["printer"]["queued"] is True     # answered at once...
    for _ in range(50):                                                     # ...written in the background
        done = getattr(client.app.state, "last_printer_write", None)
        if done:
            break
        time.sleep(0.05)
    assert done["ok"] is True and done["spool_id"] == spool["id"]
    assert client.get("/api/printer").json()["external"]["type"] == "TPU"


def test_load_route_skips_printer_while_printing(client):
    from spoolsync.printer.adapter import PrinterSnapshot

    printer = FakePrinter()
    client.app.state.creality = cl.CrealityLink("10.0.0.9", connect=printer.connect, timeout=0.5)
    client.app.state.watcher.last_snapshot = PrinterSnapshot(connected=True, state="printing")
    spool = client.post("/api/spools", json={"preset_id": 1, "colour_hex": "#FFFFFF", "remaining_g": 500}).json()
    r = client.post(f"/api/spools/{spool['id']}/load").json()
    assert r["printer"]["skipped"] is True
    assert not [m for m in printer.sent if m["method"] == "set"]


def test_link_is_off_for_the_fake_adapter(client):
    assert client.app.state.creality is None
    assert client.get("/api/printer").json()["external"] is None


def test_cfs_materials_and_write():
    printer = FakePrinter()
    # INVENTED FIXTURE - replace with real data (CFS box shape per ha_creality_ws)
    printer.box["materialBoxs"].append({"id": 1, "state": 1, "type": 0, "materials": [
        {"id": i, "vendor": "Generic", "type": "PLA", "color": "#0ffffff", "name": "Generic PLA",
         "rfid": "", "state": 1} for i in range(4)]})
    link = cl.CrealityLink("k2", connect=printer.connect)
    slots = cl.cfs_materials(link.fetch())
    assert sorted(slots) == [1, 2, 3, 4] and slots[3]["box_id"] == 1 and slots[3]["slot_id"] == 2
    spool = {"material": "PETG", "colour_hex": "#E53935", "label": "Cherry Red PETG", "brand": "Sunlu"}
    result = link.set_cfs_material(3, spool, None)
    assert result["ok"], result
    sent = [m for m in printer.sent if m["method"] == "set"][0]["params"]["modifyMaterial"]
    assert sent["boxId"] == 1 and sent["id"] == 2 and "rfid" not in sent
    assert cl.cfs_materials(link.fetch())[3]["colour_hex"] == "#E53935"
    assert not link.set_cfs_material(9, spool, None)["ok"]
