from __future__ import annotations

import sqlite3
from datetime import datetime

from spoolsync import inventory
from spoolsync import moisture
from spoolsync.box import slot_label


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _effective_protection(slot_row, group_protection=None) -> str:
    if slot_row["protection"] is not None:
        return slot_row["protection"]
    if group_protection is not None:
        return group_protection
    return "exposed"


def _slot_dict(conn: sqlite3.Connection, row, group_name=None, group_protection=None) -> dict:
    spool = None
    if row["spool_id"] is not None:
        spool = inventory.get_spool(conn, row["spool_id"])

    if row["group_id"] is None:
        label = row["name"]
        position = None
    else:
        if group_name is None:
            group = conn.execute(
                "SELECT name FROM storage_groups WHERE id = ?", (row["group_id"],)
            ).fetchone()
            group_name = group["name"] if group else ""
        label = f"{group_name} · {row['position']}"
        position = row["position"]

    return {
        "id": row["id"],
        "name": row["name"],
        "label": label,
        "position": position,
        "group_id": row["group_id"],
        "protection": _effective_protection(row, group_protection),
        "spool": spool,
    }


def _group_dict(conn: sqlite3.Connection, group_id: int) -> dict:
    group = conn.execute(
        "SELECT id, name, protection, sort FROM storage_groups WHERE id = ?", (group_id,)
    ).fetchone()
    if group is None:
        raise ValueError("group not found")

    slots = [
        _slot_dict(conn, row, group["name"], group["protection"])
        for row in conn.execute(
            "SELECT id, name, position, group_id, protection, spool_id "
            "FROM storage_slots WHERE group_id = ? ORDER BY position",
            (group_id,),
        )
    ]
    return {
        "id": group["id"],
        "name": group["name"],
        "protection": group["protection"],
        "slots": slots,
    }


def create_group(conn: sqlite3.Connection, name: str, slots: int, protection: str = "exposed") -> dict:
    if not isinstance(slots, int) or isinstance(slots, bool) or slots < 1 or slots > 32:
        raise ValueError("slots must be between 1 and 32")

    with conn:
        try:
            cursor = conn.execute(
                "INSERT INTO storage_groups (name, protection, sort, created_at) VALUES (?, ?, 0, ?)",
                (name, protection, _now()),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError("duplicate group name") from exc
        group_id = cursor.lastrowid

        for position in range(1, slots + 1):
            conn.execute(
                "INSERT INTO storage_slots (group_id, name, position, protection, spool_id, created_at) "
                "VALUES (?, ?, ?, NULL, NULL, ?)",
                (group_id, str(position), position, _now()),
            )

    return _group_dict(conn, group_id)


def add_group_slot(conn: sqlite3.Connection, group_id: int) -> dict:
    group = conn.execute(
        "SELECT id, name, protection FROM storage_groups WHERE id = ?", (group_id,)
    ).fetchone()
    if group is None:
        raise ValueError("group not found")

    row = conn.execute(
        "SELECT MAX(position) AS max_position FROM storage_slots WHERE group_id = ?",
        (group_id,),
    ).fetchone()
    position = (row["max_position"] or 0) + 1

    with conn:
        cursor = conn.execute(
            "INSERT INTO storage_slots (group_id, name, position, protection, spool_id, created_at) "
            "VALUES (?, ?, ?, NULL, NULL, ?)",
            (group_id, str(position), position, _now()),
        )
        slot_id = cursor.lastrowid

    slot = conn.execute(
        "SELECT id, name, position, group_id, protection, spool_id FROM storage_slots WHERE id = ?",
        (slot_id,),
    ).fetchone()
    return _slot_dict(conn, slot, group["name"], group["protection"])


def update_group(
    conn: sqlite3.Connection,
    group_id: int,
    name: str | None = None,
    protection: str | None = None,
) -> dict:
    fields = {}
    if name is not None:
        fields["name"] = name
    if protection is not None:
        fields["protection"] = protection

    if not fields:
        return _group_dict(conn, group_id)

    assignments = ", ".join(f"{key} = ?" for key in fields)
    values = list(fields.values()) + [group_id]

    with conn:
        try:
            cursor = conn.execute(
                f"UPDATE storage_groups SET {assignments} WHERE id = ?", values
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError("duplicate group name") from exc
        if cursor.rowcount == 0:
            raise ValueError("group not found")

    return _group_dict(conn, group_id)


def delete_group(conn: sqlite3.Connection, group_id: int) -> None:
    occupied = conn.execute(
        "SELECT COUNT(*) AS count FROM storage_slots WHERE group_id = ? AND spool_id IS NOT NULL",
        (group_id,),
    ).fetchone()
    if occupied["count"]:
        raise ValueError("group not empty")

    with conn:
        conn.execute("DELETE FROM storage_slots WHERE group_id = ?", (group_id,))
        conn.execute("DELETE FROM storage_groups WHERE id = ?", (group_id,))


def create_slot(conn: sqlite3.Connection, name: str, protection: str = "exposed") -> dict:
    with conn:
        cursor = conn.execute(
            "INSERT INTO storage_slots (group_id, name, position, protection, spool_id, created_at) "
            "VALUES (NULL, ?, 0, ?, NULL, ?)",
            (name, protection, _now()),
        )
        slot_id = cursor.lastrowid

    slot = conn.execute(
        "SELECT id, name, position, group_id, protection, spool_id FROM storage_slots WHERE id = ?",
        (slot_id,),
    ).fetchone()
    return _slot_dict(conn, slot)


def _slot_with_group_context(conn: sqlite3.Connection, slot_id: int) -> dict:
    slot = conn.execute(
        "SELECT id, name, position, group_id, protection, spool_id FROM storage_slots WHERE id = ?",
        (slot_id,),
    ).fetchone()
    if slot is None:
        raise ValueError("slot not found")

    group_name = None
    group_protection = None
    if slot["group_id"] is not None:
        group = conn.execute(
            "SELECT name, protection FROM storage_groups WHERE id = ?",
            (slot["group_id"],),
        ).fetchone()
        if group is not None:
            group_name = group["name"]
            group_protection = group["protection"]

    return _slot_dict(conn, slot, group_name, group_protection)


def update_slot(
    conn: sqlite3.Connection,
    slot_id: int,
    name: str | None = None,
    protection: str | None = None,
) -> dict:
    fields = {}
    if name is not None:
        fields["name"] = name
    if protection is not None:
        fields["protection"] = protection

    if not fields:
        return _slot_with_group_context(conn, slot_id)

    assignments = ", ".join(f"{key} = ?" for key in fields)
    values = list(fields.values()) + [slot_id]

    with conn:
        cursor = conn.execute(
            f"UPDATE storage_slots SET {assignments} WHERE id = ?", values
        )
        if cursor.rowcount == 0:
            raise ValueError("slot not found")

    return _slot_with_group_context(conn, slot_id)


def delete_slot(conn: sqlite3.Connection, slot_id: int) -> None:
    slot = conn.execute(
        "SELECT id, spool_id FROM storage_slots WHERE id = ?", (slot_id,)
    ).fetchone()
    if slot is None:
        raise ValueError("slot not found")
    if slot["spool_id"] is not None:
        raise ValueError("slot not empty")

    with conn:
        conn.execute("DELETE FROM storage_slots WHERE id = ?", (slot_id,))


def list_storage(conn: sqlite3.Connection) -> dict:
    groups = []
    for group in conn.execute(
        "SELECT id, name, protection, sort FROM storage_groups ORDER BY sort, name"
    ):
        groups.append(_group_dict(conn, group["id"]))

    standalone = [
        _slot_dict(conn, row)
        for row in conn.execute(
            "SELECT id, name, position, group_id, protection, spool_id "
            "FROM storage_slots WHERE group_id IS NULL ORDER BY name"
        )
    ]

    return {"groups": groups, "standalone": standalone}


def _storage_place(conn: sqlite3.Connection, spool_id: int) -> dict | None:
    row = conn.execute(
        "SELECT s.id, s.name, s.position, s.group_id, s.protection, g.name AS group_name, g.protection AS group_protection "
        "FROM storage_slots AS s LEFT JOIN storage_groups AS g ON g.id = s.group_id "
        "WHERE s.spool_id = ?",
        (spool_id,),
    ).fetchone()
    if row is None:
        return None

    if row["group_id"] is None:
        label = row["name"]
    else:
        label = f"{row['group_name']} · {row['position']}"

    return {
        "kind": "storage",
        "label": label,
        "slot_id": row["id"],
        "protection": _effective_protection(row, row["group_protection"]),
    }


def place_of(conn: sqlite3.Connection, spool_id: int) -> dict:
    spool = inventory.get_spool(conn, spool_id)
    if spool is None:
        return {"kind": "none", "label": "Unplaced", "slot_id": None, "protection": "exposed"}

    storage = _storage_place(conn, spool_id)
    if storage is not None:
        return storage

    loaded = conn.execute(
        "SELECT 1 FROM slots WHERE printer_id = 1 AND slot_no = 0 AND spool_id = ?",
        (spool_id,),
    ).fetchone()
    if loaded is not None:
        return {"kind": "printer", "label": "On printer", "slot_id": None, "protection": "exposed"}

    cfs = conn.execute(
        "SELECT slot_no FROM slots WHERE printer_id = 1 AND slot_no BETWEEN 1 AND 16 AND spool_id = ?",
        (spool_id,),
    ).fetchone()
    if cfs is not None:
        return {
            "kind": "cfs",
            "label": slot_label(cfs["slot_no"]),
            "slot_id": None,
            "protection": "sealed",
        }

    return {"kind": "none", "label": "Unplaced", "slot_id": None, "protection": "exposed"}


def _clear_spool_places(conn: sqlite3.Connection, spool_id: int) -> None:
    conn.execute("UPDATE storage_slots SET spool_id = NULL WHERE spool_id = ?", (spool_id,))
    conn.execute("UPDATE slots SET spool_id = NULL WHERE printer_id = 1 AND spool_id = ?", (spool_id,))


def move_spool(
    conn: sqlite3.Connection,
    spool_id: int,
    slot_id: int | None,
    now: datetime | None = None,
) -> dict:
    spool = inventory.get_spool(conn, spool_id)
    if spool is None:
        raise ValueError("spool not found")

    moisture.update_spool(conn, spool_id, now)

    with conn:
        current_storage = conn.execute(
            "SELECT id FROM storage_slots WHERE spool_id = ?", (spool_id,)
        ).fetchone()
        previous_storage_id = current_storage["id"] if current_storage is not None else None

        target = None
        if slot_id is not None:
            target = conn.execute(
                "SELECT id, spool_id FROM storage_slots WHERE id = ?", (slot_id,)
            ).fetchone()
            if target is None:
                raise ValueError("unknown slot")

        other_id = target["spool_id"] if target is not None else None
        if other_id is not None and other_id != spool_id:
            moisture.update_spool(conn, other_id, now)

        _clear_spool_places(conn, spool_id)

        if other_id is not None and other_id != spool_id:
            conn.execute(
                "UPDATE storage_slots SET spool_id = NULL WHERE spool_id = ?",
                (other_id,),
            )
            if previous_storage_id is not None:
                conn.execute(
                    "UPDATE storage_slots SET spool_id = ? WHERE id = ?",
                    (other_id, previous_storage_id),
                )

        if slot_id is not None:
            conn.execute(
                "UPDATE storage_slots SET spool_id = ? WHERE id = ?",
                (spool_id, slot_id),
            )

    return {
        "spool": inventory.get_spool(conn, spool_id),
        "swapped": inventory.get_spool(conn, other_id) if other_id is not None and other_id != spool_id else None,
    }


def _home_destination(conn: sqlite3.Connection, spool_id: int, requested: int | None = None) -> int | None:
    if requested is not None:
        return requested

    row = conn.execute(
        "SELECT home_slot_id FROM spools WHERE id = ?", (spool_id,)
    ).fetchone()
    home_slot_id = row["home_slot_id"] if row is not None else None
    if home_slot_id is None:
        return None

    slot = conn.execute(
        "SELECT id, spool_id FROM storage_slots WHERE id = ?", (home_slot_id,)
    ).fetchone()
    if slot is not None and slot["spool_id"] is None:
        return home_slot_id
    return None


def _unload_core(conn: sqlite3.Connection, spool_id: int, slot_id: int | None = None) -> None:
    conn.execute(
        "UPDATE slots SET spool_id = NULL WHERE printer_id = 1 AND slot_no = 0 AND spool_id = ?",
        (spool_id,),
    )

    destination = _home_destination(conn, spool_id, slot_id)
    if destination is not None:
        target = conn.execute(
            "SELECT id, spool_id FROM storage_slots WHERE id = ?", (destination,)
        ).fetchone()
        if target is None:
            raise ValueError("unknown slot")
        if target["spool_id"] is not None and target["spool_id"] != spool_id:
            raise ValueError("slot not empty")

    conn.execute("UPDATE storage_slots SET spool_id = NULL WHERE spool_id = ?", (spool_id,))
    if destination is not None:
        conn.execute(
            "UPDATE storage_slots SET spool_id = ? WHERE id = ?",
            (spool_id, destination),
        )


def _set_printer_slot_zero(conn: sqlite3.Connection, spool_id: int) -> None:
    cursor = conn.execute(
        "UPDATE slots SET spool_id = ? WHERE printer_id = 1 AND slot_no = 0",
        (spool_id,),
    )
    if cursor.rowcount == 0:
        conn.execute(
            "INSERT INTO slots (printer_id, slot_no, spool_id) VALUES (1, 0, ?)",
            (spool_id,),
        )


def load_spool(conn: sqlite3.Connection, spool_id: int, now: datetime | None = None) -> dict:
    spool = inventory.get_spool(conn, spool_id)
    if spool is None:
        raise ValueError("spool not found")

    loaded = conn.execute(
        "SELECT spool_id FROM slots WHERE printer_id = 1 AND slot_no = 0 AND spool_id IS NOT NULL"
    ).fetchone()
    other_id = loaded["spool_id"] if loaded is not None and loaded["spool_id"] != spool_id else None

    moisture.update_spool(conn, spool_id, now)
    if other_id is not None:
        moisture.update_spool(conn, other_id, now)

    with conn:
        if other_id is not None:
            _unload_core(conn, other_id)

        current_storage = conn.execute(
            "SELECT id FROM storage_slots WHERE spool_id = ?", (spool_id,)
        ).fetchone()
        if current_storage is not None:
            home_slot_id = current_storage["id"]
        else:
            home_row = conn.execute(
                "SELECT home_slot_id FROM spools WHERE id = ?", (spool_id,)
            ).fetchone()
            home_slot_id = home_row["home_slot_id"] if home_row is not None else None

        conn.execute(
            "UPDATE spools SET home_slot_id = ? WHERE id = ?",
            (home_slot_id, spool_id),
        )
        conn.execute("UPDATE storage_slots SET spool_id = NULL WHERE spool_id = ?", (spool_id,))
        _set_printer_slot_zero(conn, spool_id)

    return inventory.get_spool(conn, spool_id)


def unload_spool(
    conn: sqlite3.Connection,
    spool_id: int,
    slot_id: int | None = None,
    now: datetime | None = None,
) -> dict:
    spool = inventory.get_spool(conn, spool_id)
    if spool is None:
        raise ValueError("spool not found")

    moisture.update_spool(conn, spool_id, now)

    with conn:
        _unload_core(conn, spool_id, slot_id)

    return inventory.get_spool(conn, spool_id)
