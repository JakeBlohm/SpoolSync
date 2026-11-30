"""Skip one part of a running print (Klipper exclude_object).

OrcaSlicer labels each part in the gcode (Print settings -> Others -> "Label objects" + "Exclude objects":
EXCLUDE_OBJECT_DEFINE / _START / _END). Klipper's `exclude_object` object then lists the parts, and
`EXCLUDE_OBJECT NAME=<part>` makes the printer leave that part out for the rest of the print.
"""
from __future__ import annotations

import re

from .control import ControlError

QUERY = ["exclude_object", "print_stats"]
# Klipper splits gcode parameters on spaces; Orca's names never have any (it uses _)
_SAFE_NAME = re.compile(r"^[A-Za-z0-9_.\-+#@()\[\]]{1,120}$")


def objects(adapter) -> dict:
    data = adapter.query(QUERY)
    if data is None:
        raise ControlError(502, "printer unreachable")
    state = (data.get("print_stats") or {}).get("state", "")
    eo = data.get("exclude_object")
    if not isinstance(eo, dict):
        return {"supported": False, "state": state, "objects": [], "current": None,
                "reason": "The printer's firmware doesn't have exclude_object turned on."}
    excluded = {str(n).upper() for n in eo.get("excluded_objects") or []}
    current = eo.get("current_object")
    out = []
    for obj in eo.get("objects") or []:
        if not isinstance(obj, dict) or not obj.get("name"):
            continue
        name = str(obj["name"])
        out.append({
            "name": name,
            "center": obj.get("center"),
            "polygon": obj.get("polygon"),
            "excluded": name.upper() in excluded,
            "current": bool(current) and name.upper() == str(current).upper(),
        })
    return {"supported": True, "state": state, "objects": out, "current": current, "reason": ""}


def exclude(adapter, name: str) -> dict:
    name = (name or "").strip()
    if not _SAFE_NAME.fullmatch(name):
        raise ControlError(400, "that part name can't be sent to the printer")
    info = objects(adapter)
    if not info["supported"]:
        raise ControlError(409, info["reason"])
    if info["state"] not in ("printing", "paused"):
        raise ControlError(409, "no print is running")
    match = next((o for o in info["objects"] if o["name"].upper() == name.upper()), None)
    if match is None:
        raise ControlError(404, "the printer doesn't know a part called " + name)
    if match["excluded"]:
        return {"ok": True, "already": True}
    left = [o for o in info["objects"] if not o["excluded"] and o is not match]
    if not left:
        raise ControlError(409, "that's the last part left - cancel the print instead")
    if not adapter.run_gcode("EXCLUDE_OBJECT NAME=" + match["name"]):
        raise ControlError(502, "printer command failed")
    return {"ok": True, "already": False}
