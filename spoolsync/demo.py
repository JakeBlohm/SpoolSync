from __future__ import annotations

import sqlite3

from . import inventory
from .usage import UsageEngine


def seed_demo(conn, bus) -> None:
    row = conn.execute("SELECT COUNT(*) FROM spools").fetchone()
    if row[0] != 0:
        return

    specs = [
        (3, "#000000", "Black", 640.0, ""),
        (6, "#FFFFFF", "White", 820.0, ""),
        (1, "#E53935", "Red", 85.0, ""),
        (10, "#1E88E5", "Blue", 1000.0, ""),
        (13, "#FFFFFF", "White", 300.0, "Shelf"),
    ]

    for target_id, (preset_id, colour_hex, colour_name, remaining_g, location) in enumerate(
        specs, start=100
    ):
        spool = inventory.create_spool(
            conn,
            preset_id,
            colour_hex=colour_hex,
            colour_name=colour_name,
            remaining_g=remaining_g,
            location=location,
        )
        if spool["id"] != target_id:
            conn.execute(
                "UPDATE spools SET id = ? WHERE id = ?",
                (target_id, spool["id"]),
            )
            conn.commit()

    try:
        conn.execute("UPDATE sqlite_sequence SET seq = 104 WHERE name = 'spools'")
        conn.commit()
    except sqlite3.OperationalError:
        pass

    engine = UsageEngine(conn, bus)

    engine.start(
        "benchy_petg.gcode",
        "; filament used [g] = 12.50",
        {1: 100},
    )
    engine.finish("complete", 1.0)

    engine.start(
        "logo_multi.gcode",
        "; filament used [g] = 20.00, 8.00",
        {1: 100, 2: 101},
    )
    engine.finish("cancelled", 0.4)
    conn.commit()
