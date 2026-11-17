from __future__ import annotations

import sqlite3

from spoolsync import inventory
from spoolsync.box import SlotReading


def match_slot(conn: sqlite3.Connection, reading: SlotReading) -> int | None:
    if not reading.present:
        return None

    if reading.serial.isdigit() and int(reading.serial) >= 100:
        row = conn.execute(
            "SELECT id FROM spools WHERE id = ? AND archived = 0",
            (int(reading.serial),),
        ).fetchone()
        if row is not None:
            return row[0]

    query = (
        "SELECT s.id FROM spools s JOIN presets p ON s.preset_id = p.id "
        "WHERE s.archived = 0 AND LOWER(s.colour_hex) = LOWER(?)"
    )
    params: list[str] = [reading.colour_hex]

    if reading.material_code:
        query += " AND p.cfs_material_code = ?"
        params.append(reading.material_code)
    elif reading.material_name:
        query += " AND LOWER(p.material) = LOWER(?)"
        params.append(reading.material_name)

    if reading.vendor_code and reading.vendor_code != "0000":
        query += " AND p.cfs_vendor_code = ?"
        params.append(reading.vendor_code)

    rows = conn.execute(query, params).fetchall()
    if len(rows) == 1:
        return rows[0][0]
    return None
