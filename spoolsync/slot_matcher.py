from __future__ import annotations

import sqlite3

from spoolsync import inventory
from spoolsync.box import SlotReading


def match_slot(conn: sqlite3.Connection, reading: SlotReading) -> int | None:
    if not reading.present:
        return None

    if reading.serial.isdigit() and int(reading.serial) >= 100:
        # SpoolSync writes its spool number as the tag serial. A genuine Creality tag has its own
        # serial that could equal one of ours by chance, so the colour must agree too.
        row = conn.execute(
            "SELECT id, colour_hex FROM spools WHERE id = ? AND archived = 0",
            (int(reading.serial),),
        ).fetchone()
        if row is not None and (not reading.colour_hex or not row[1]
                                or row[1].lower() == reading.colour_hex.lower()):
            return row[0]

    from spoolsync.cfs_codes import effective

    rows = conn.execute(
        "SELECT s.id, s.finish, s.preset_id FROM spools s "
        "WHERE s.archived = 0 AND LOWER(s.colour_hex) = LOWER(?)",
        (reading.colour_hex,),
    ).fetchall()
    matches = []
    for spool_id, finish, preset_id in rows:
        preset = inventory.get_preset(conn, preset_id) or {}
        codes = effective(preset, finish or "")
        if reading.material_code:
            if codes["material_code"] != reading.material_code:
                continue
        elif reading.material_name and (preset.get("material") or "").lower() != reading.material_name.lower():
            continue
        if reading.vendor_code and reading.vendor_code != "0000" and codes["vendor_code"] != reading.vendor_code:
            continue
        matches.append(spool_id)
    if len(matches) == 1:
        return matches[0]
    return None
