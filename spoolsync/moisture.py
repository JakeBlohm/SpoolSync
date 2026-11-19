from __future__ import annotations

import sqlite3
from datetime import datetime

from spoolsync import inventory

MATERIAL_RATES = {
    "PLA": 1 / 30,
    "PLA+": 1 / 30,
    "Silk PLA": 1 / 30,
    "PETG": 1 / 14,
    "ABS": 1 / 21,
    "ASA": 1 / 21,
    "TPU": 1 / 5,
    "PC": 1 / 7,
    "PA": 1 / 2,
    "Nylon": 1 / 2,
    "PVA": 1.0,
}
DEFAULT_RATE = 1 / 14
PROTECTION = {"exposed": 1.0, "container": 0.25, "sealed": 0.1}
DRY_PER_HOUR = 0.25
MAX_MOISTURE = 1.5


def _now_dt(now: datetime | None) -> datetime:
    return now if now is not None else datetime.now()


def _now_iso(now: datetime | None) -> str:
    return _now_dt(now).isoformat(timespec="seconds")


def _parse_dt(value: str | None, fallback: datetime) -> datetime:
    if not value:
        return fallback
    return datetime.fromisoformat(value)


def rate_for(preset: dict) -> float:
    if preset is None:
        return DEFAULT_RATE

    rate = preset.get("moisture_rate")
    if rate is not None:
        return float(rate)

    material = preset.get("material")
    if material in MATERIAL_RATES:
        return MATERIAL_RATES[material]

    return DEFAULT_RATE


def advance(moisture: float, rate_per_day: float, protection: str, hours: float) -> float:
    hours = max(0.0, float(hours))
    if protection == "drying":
        value = float(moisture) - DRY_PER_HOUR * hours
    else:
        multiplier = PROTECTION.get(protection, 1.0)
        value = float(moisture) + float(rate_per_day) * multiplier * hours / 24.0
    return max(0.0, min(MAX_MOISTURE, value))


def status(m: float) -> str:
    if m < 0.5:
        return "dry"
    if m < 1.0:
        return "ok"
    return "needs drying"


def status_for(moisture: float) -> str:
    return status(moisture)


def _spool_base(conn: sqlite3.Connection, spool_id: int):
    return conn.execute(
        """
        SELECT preset_id, moisture, moisture_updated_at, created_at
        FROM spools
        WHERE id = ?
        """,
        (spool_id,),
    ).fetchone()


def _protection_for(conn: sqlite3.Connection, spool_id: int) -> str:
    from spoolsync import storage

    return storage.place_of(conn, spool_id)["protection"]


def current(conn: sqlite3.Connection, spool: dict, now: datetime | None = None) -> float:
    spool_id = spool.get("id") if isinstance(spool, dict) else spool
    if spool_id is None:
        return 0.0

    row = _spool_base(conn, spool_id)
    if row is None:
        return 0.0

    now_dt = _now_dt(now)
    base_dt = _parse_dt(row["moisture_updated_at"] or row["created_at"], now_dt)
    hours = max(0.0, (now_dt - base_dt).total_seconds() / 3600.0)

    preset = None
    if isinstance(spool, dict) and spool.get("preset_id") is not None:
        preset = inventory.get_preset(conn, spool["preset_id"])
    elif row["preset_id"] is not None:
        preset = inventory.get_preset(conn, row["preset_id"])

    return advance(
        float(row["moisture"] or 0.0),
        rate_for(preset),
        _protection_for(conn, spool_id),
        hours,
    )


def update_spool(conn: sqlite3.Connection, spool_id: int, now: datetime | None = None) -> float:
    row = _spool_base(conn, spool_id)
    if row is None:
        return 0.0

    value = current(
        conn,
        {"id": spool_id, "preset_id": row["preset_id"]},
        now,
    )
    now_iso = _now_iso(now)

    with conn:
        conn.execute(
            "UPDATE spools SET moisture = ?, moisture_updated_at = ? WHERE id = ?",
            (round(value, 6), now_iso, spool_id),
        )

    return value


def tick_all(conn: sqlite3.Connection, now: datetime | None = None) -> int:
    rows = conn.execute("SELECT id FROM spools WHERE archived = 0").fetchall()
    for row in rows:
        update_spool(conn, row["id"], now)
    return len(rows)


def mark_dried(conn: sqlite3.Connection, spool_id: int, now: datetime | None = None) -> dict | None:
    row = conn.execute("SELECT id FROM spools WHERE id = ?", (spool_id,)).fetchone()
    if row is None:
        return None

    now_iso = _now_iso(now)
    with conn:
        conn.execute(
            "UPDATE spools SET moisture = 0, moisture_updated_at = ?, dried_at = ? WHERE id = ?",
            (now_iso, now_iso, spool_id),
        )

    return inventory.get_spool(conn, spool_id)
