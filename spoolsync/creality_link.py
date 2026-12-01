"""Read-mostly link to the K2's own Creality WebSocket (port 9999).

This is what Creality's app and Home Assistant's ha_creality_ws use. Confirmed on the
owner's K2 (19 Nov 2026):
- send {"method":"get","params":{"ReqPrinterPara":1}} and {"method":"get","params":{"boxsInfo":1}};
  boxsInfo is ONLY sent when asked for.
- boxsInfo.materialBoxs[]: type 0 = a CFS unit, type 1 = the external spool holder; each has
  materials[] with vendor/type/name/color ("#0RRGGBB")/percent/rfid/selected/state.
- writing a slot's filament: {"method":"set","params":{"modifyMaterial":{"boxId","id","type",...}}}
  - the printer merges the keys it gets, so only send what should change (an empty rfid would
  wipe a tag link). Never while printing.

Reference implementation: github.com/3dg1luk43/ha_creality_ws (ws_client.py, utils.py).
"""
from __future__ import annotations

import json
import time

EXTERNAL_TYPE = 1
CFS_TYPE = 0

# Creality's own material type names; anything else is sent as typed.
_BASE_TYPES = {
    "PLA+": "PLA",
    "SILK PLA": "PLA",
    "PLA-SILK": "PLA",
    "NYLON": "PA",
}


def creality_type(material: str) -> str:
    name = " ".join(str(material or "").split()).upper()
    return _BASE_TYPES.get(name, name) or "PLA"


def to_creality_colour(hex_colour: str) -> str:
    """'#9EA7AE' -> '#09ea7ae' (Creality's 0RRGGBB form)."""
    value = str(hex_colour or "").lstrip("#")
    if len(value) != 6:
        raise ValueError("colour must be #RRGGBB")
    int(value, 16)
    return "#0" + value.lower()


def from_creality_colour(value: str) -> str:
    """'#09ea7ae' / '09ea7ae' / '#9ea7ae' -> '#9EA7AE' ('' if unreadable)."""
    text = str(value or "").lstrip("#")
    if len(text) == 7 and text[0] == "0":
        text = text[1:]
    if len(text) != 6:
        return ""
    try:
        int(text, 16)
    except ValueError:
        return ""
    return "#" + text.upper()


def external_material(state: dict | None) -> dict | None:
    """The external holder's filament as the printer reports it, or None."""
    boxes = ((state or {}).get("boxsInfo") or {}).get("materialBoxs") or []
    for box in boxes:
        if isinstance(box, dict) and box.get("type") == EXTERNAL_TYPE:
            materials = box.get("materials") or []
            mat = materials[0] if materials and isinstance(materials[0], dict) else {}
            return {
                "box_id": box.get("id", 0),
                "slot_id": mat.get("id", 0),
                "type": mat.get("type", ""),
                "name": mat.get("name", ""),
                "vendor": mat.get("vendor", ""),
                "colour_hex": from_creality_colour(mat.get("color", "")),
                "percent": mat.get("percent"),
                "selected": bool(mat.get("selected")),
                "min_temp": mat.get("minTemp"),
                "max_temp": mat.get("maxTemp"),
            }
    return None


def cfs_materials(state: dict | None) -> dict[int, dict]:
    """Each CFS slot's filament as the printer reports it, keyed by SpoolSync slot_no
    (1..16 = 1A..4D): CFS boxes (type 0) in id order, materials in id order."""
    boxes = ((state or {}).get("boxsInfo") or {}).get("materialBoxs") or []
    cfs = sorted((b for b in boxes if isinstance(b, dict) and b.get("type") == CFS_TYPE),
                 key=lambda b: b.get("id", 0))
    out: dict[int, dict] = {}
    for unit, box in enumerate(cfs[:4]):
        mats = sorted((m for m in box.get("materials") or [] if isinstance(m, dict)),
                      key=lambda m: m.get("id", 0))
        for index, mat in enumerate(mats[:4]):
            out[unit * 4 + index + 1] = {
                "box_id": box.get("id", 0),
                "slot_id": mat.get("id", index),
                "type": mat.get("type", ""),
                "name": mat.get("name", ""),
                "vendor": mat.get("vendor", ""),
                "colour_hex": from_creality_colour(mat.get("color", "")),
                "rfid": mat.get("rfid", ""),
                "state": mat.get("state"),
                "selected": bool(mat.get("selected")),
            }
    return out


def selected_slot(state: dict | None) -> int | None:
    """The slot the K2 says is feeding the toolhead: 1..16 for a CFS slot, 0 for the external
    holder, None if it doesn't say (each material has selected = 1 for the one in use)."""
    for n, m in cfs_materials(state).items():
        if m.get("selected"):
            return n
    ext = external_material(state)
    if ext and ext.get("selected"):
        return 0
    return None


def material_payload(spool: dict, preset: dict | None, box_id: int = 0, slot_id: int = 0) -> dict:
    """modifyMaterial payload for a SpoolSync spool. Only keys we mean to set (no rfid)."""
    preset = preset or {}
    payload = {
        "boxId": int(box_id),
        "id": int(slot_id),
        "type": creality_type(spool.get("material") or preset.get("material") or ""),
        "name": str(spool.get("label") or preset.get("name") or "")[:40],
        "vendor": str(spool.get("brand") or preset.get("brand") or "Generic")[:20],
        "color": to_creality_colour(spool.get("colour_hex") or "#FFFFFF"),
    }
    # the spool's colour can have its own temps (preset colour temps); else the preset's
    nozzle = spool.get("nozzle_temp") or preset.get("nozzle_temp")
    if isinstance(nozzle, (int, float)) and nozzle > 0:
        payload["minTemp"] = int(nozzle) - 20
        payload["maxTemp"] = int(nozzle) + 20
    return payload


GCODE_ROOT = "/mnt/UDISK/printer_data/gcodes/"   # where the K2 keeps Moonraker's gcodes (printFileName)


def color_match_list(mapping: dict[int, int], state: dict | None) -> list[dict]:
    """{gcode filament index (0-based) -> CFS slot_no} -> the K2's colorMatch list. The K2 matches
    by gcode tool: filament 1 is "T1A", 2 is "T1B", ... (as Creality Print / OrcaSlicer send it,
    and as the K2 reports colorMatch back); boxId / materialId say which CFS slot feeds it."""
    slots = cfs_materials(state)
    out = []
    for index in sorted(mapping):
        slot = slots.get(int(mapping[index]))
        if slot is None:
            raise ValueError(f"the printer doesn't report CFS slot {mapping[index]}")
        out.append({"id": "T1" + chr(ord("A") + int(index)), "type": slot["type"],
                    "color": to_creality_colour(slot["colour_hex"]),
                    "boxId": int(slot["box_id"]), "materialId": int(slot["slot_id"])})
    return out


def _default_connect(uri: str, timeout: float):
    from websockets.sync.client import connect

    return connect(uri, open_timeout=timeout, close_timeout=1)


class CrealityLink:
    """Short-lived connections (connect, ask, close) - nothing stays open, so a printer
    reboot or Wi-Fi blip can't wedge anything. `connect` is injectable for tests."""

    def __init__(self, host: str, port: int = 9999, timeout: float = 4.0, connect=None):
        self.host = host
        self.port = port
        self.timeout = timeout
        self._connect = connect or _default_connect
        self._cache: dict | None = None
        self._cache_at = 0.0

    @property
    def uri(self) -> str:
        return f"ws://{self.host}:{self.port}"

    def _exchange(self, messages: list[dict], wait_for: str | None, seconds: float) -> dict:
        state: dict = {}
        with self._connect(self.uri, self.timeout) as ws:
            for message in messages:
                ws.send(json.dumps(message))
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                try:
                    raw = ws.recv(timeout=max(0.05, end - time.monotonic()))
                except TimeoutError:
                    break
                try:
                    data = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                if isinstance(data, dict):
                    state.update(data)
                    if wait_for and wait_for in data:
                        # got what we came for - read a moment longer for the rest, then stop
                        end = min(end, time.monotonic() + 0.2)
        return state

    def fetch(self) -> dict | None:
        """Printer params + boxsInfo, or None if the printer can't be reached."""
        try:
            state = self._exchange(
                [{"method": "get", "params": {"ReqPrinterPara": 1}},
                 {"method": "get", "params": {"boxsInfo": 1}}],
                wait_for="boxsInfo",
                seconds=self.timeout,
            )
        except Exception:
            return None
        if state:
            self._cache, self._cache_at = state, time.monotonic()
        return state or None

    def state(self, max_age: float = 20.0) -> dict | None:
        if self._cache is not None and time.monotonic() - self._cache_at < max_age:
            return self._cache
        return self.fetch()

    def video_list(self) -> list[dict]:
        """The printer's own timelapse list (what the Creality app shows): reqElapseVideoList.
        Items have videoname, video (full path), size, starttime, printtime, gcodename, printId.
        Raises if the printer can't be reached."""
        state = self._exchange([{"method": "get", "params": {"reqElapseVideoList": 1}}],
                               wait_for="elapseVideoList", seconds=max(self.timeout, 6.0))
        for key, value in state.items():
            if "video" in key.lower() and isinstance(value, list):
                return [v for v in value if isinstance(v, dict) and (v.get("videoname") or v.get("video"))]
        return []

    def remove_video(self, path: str, print_id: str = "") -> None:
        """Delete one timelapse on the printer (the app's delete: ctrlVideoFiles remove)."""
        self._exchange([{"method": "set", "params": {"ctrlVideoFiles": {
            "cmd": "remove", "printId": print_id or "", "file": path}}}], wait_for=None, seconds=1.0)

    def external(self, max_age: float = 20.0) -> dict | None:
        return external_material(self.state(max_age))

    def set_external_material(self, spool: dict, preset: dict | None) -> dict:
        """Write the spool's filament to the external holder and read it back."""
        # box/slot ids come from the cached state (the feed poll refreshes it every 2 s)
        current = external_material(self.state(max_age=10))
        if current is None:
            return {"ok": False, "message": "printer's Creality link (port 9999) not reachable"}
        payload = material_payload(spool, preset, current["box_id"], current["slot_id"])
        try:
            self._exchange([{"method": "set", "params": {"modifyMaterial": payload}}], None, 0.5)
        except Exception as exc:
            return {"ok": False, "message": f"write failed: {type(exc).__name__}"}
        after = external_material(self.fetch())
        ok = bool(after) and after["type"] == payload["type"] and \
            after["colour_hex"] == from_creality_colour(payload["color"])
        return {
            "ok": ok,
            "message": "" if ok else "printer didn't confirm the new filament",
            "sent": payload,
            "printer_reports": after,
        }

    def start_multicolour(self, path: str, mapping: dict[int, int]) -> list[dict]:
        """Start a gcode file (path under gcodes/) with each filament fed from the chosen CFS slot,
        the way Creality Print / OrcaSlicer do it: colorMatch, then multiColorPrint. A plain
        Moonraker print/start has no mapping, so the K2 printed every colour from one slot."""
        items = color_match_list(mapping, self.state(max_age=10))
        full = GCODE_ROOT + path.lstrip("/")
        self._exchange([
            {"method": "set", "params": {"colorMatch": {"path": full, "list": items}}},
            {"method": "set", "params": {"multiColorPrint": {"gcode": full, "enableSelfTest": 0}}},
        ], None, 1.5)
        return items

    def set_cfs_material(self, slot_no: int, spool: dict, preset: dict | None) -> dict:
        """Write the spool's filament to CFS slot slot_no (1..16) and read it back."""
        current = cfs_materials(self.state(max_age=10)).get(int(slot_no))
        if current is None:
            return {"ok": False, "message": f"printer doesn't report CFS slot {slot_no}"}
        payload = material_payload(spool, preset, current["box_id"], current["slot_id"])
        try:
            self._exchange([{"method": "set", "params": {"modifyMaterial": payload}}], None, 0.5)
        except Exception as exc:
            return {"ok": False, "message": f"write failed: {type(exc).__name__}"}
        after = cfs_materials(self.fetch()).get(int(slot_no))
        ok = bool(after) and after["type"] == payload["type"] and \
            after["colour_hex"] == from_creality_colour(payload["color"])
        return {
            "ok": ok,
            "message": "" if ok else "printer didn't confirm the new filament",
            "sent": payload,
            "printer_reports": after,
        }
