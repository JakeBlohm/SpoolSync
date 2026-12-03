from __future__ import annotations

import sqlite3
from datetime import datetime

from spoolsync import inventory
from spoolsync import moisture
from spoolsync.box import slot_label


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


PROTECTIONS = ("drying", "sealed", "container", "exposed")
_SLOT_COLS = ("id, name, position, group_id, protection, spool_id, print_from, materials, required_for")
_GROUP_COLS = "id, name, protection, sort, slotless, print_from, materials, required_for"


def _effective_protection(slot_row, group_protection=None) -> str:
    if slot_row["protection"] is not None:
        return slot_row["protection"]
    if group_protection is not None:
        return group_protection
    return "exposed"


def parse_materials(value) -> list[str]:
    """'TPU, pla+' -> ['TPU', 'PLA+'] (upper-case, de-duplicated, order kept)."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        items = [str(v) for v in value]
    else:
        items = str(value).split(",")
    out: list[str] = []
    for item in items:
        name = " ".join(item.split()).upper()
        if name and name not in out:
            out.append(name)
    return out


def _materials_text(value) -> str:
    return ", ".join(parse_materials(value))


def _check_protection(protection) -> None:
    if protection is not None and protection not in PROTECTIONS:
        raise ValueError("protection must be one of drying, sealed, container, exposed")


def _rules(slot_row, group_row=None) -> dict:
    """Effective print-from rules for a slot: its own value where set, else its group's."""
    def pick(key, default):
        own = slot_row[key] if key in slot_row.keys() else None
        if own is not None:
            return own
        if group_row is not None and group_row[key] is not None:
            return group_row[key]
        return default

    return {
        "print_from": bool(pick("print_from", 0)),
        "materials": parse_materials(pick("materials", "")),
        "required_for": parse_materials(pick("required_for", "")),
    }


def _group_row(conn: sqlite3.Connection, group_id):
    if group_id is None:
        return None
    return conn.execute(f"SELECT {_GROUP_COLS} FROM storage_groups WHERE id = ?", (group_id,)).fetchone()


def _feeding_id(conn: sqlite3.Connection):
    row = conn.execute(
        "SELECT spool_id FROM slots WHERE printer_id = 1 AND slot_no = 0"
    ).fetchone()
    return row["spool_id"] if row is not None else None


def _slot_label(row, group_row) -> str:
    if group_row is None:
        return row["name"]
    if group_row["slotless"]:
        return group_row["name"]
    return f"{group_row['name']} · {row['position']}"


def _slot_dict(conn: sqlite3.Connection, row, group_row=None, feeding_id=None) -> dict:
    if group_row is None and row["group_id"] is not None:
        group_row = _group_row(conn, row["group_id"])
    spool = inventory.get_spool(conn, row["spool_id"]) if row["spool_id"] is not None else None
    rules = _rules(row, group_row)
    return {
        "id": row["id"],
        "name": row["name"],
        "label": _slot_label(row, group_row),
        "position": None if group_row is None or group_row["slotless"] else row["position"],
        "group_id": row["group_id"],
        "protection": _effective_protection(row, group_row["protection"] if group_row else None),
        **rules,
        "feeding": spool is not None and spool["id"] == feeding_id,
        "spool": spool,
    }


def _group_dict(conn: sqlite3.Connection, group_id: int) -> dict:
    group = _group_row(conn, group_id)
    if group is None:
        raise ValueError("group not found")
    feeding_id = _feeding_id(conn)
    slots = [
        _slot_dict(conn, row, group, feeding_id)
        for row in conn.execute(
            f"SELECT {_SLOT_COLS} FROM storage_slots WHERE group_id = ? ORDER BY position, id",
            (group_id,),
        )
    ]
    return {
        "id": group["id"],
        "name": group["name"],
        "protection": group["protection"],
        "slotless": bool(group["slotless"]),
        "print_from": bool(group["print_from"]) and not group["slotless"],
        "materials": parse_materials(group["materials"]),
        "required_for": parse_materials(group["required_for"]),
        "slots": slots,
    }


def create_group(
    conn: sqlite3.Connection,
    name: str,
    slots: int = 0,
    protection: str = "exposed",
    slotless: bool = False,
    print_from: bool = False,
    materials=None,
    required_for=None,
) -> dict:
    _check_protection(protection)
    if not slotless and (not isinstance(slots, int) or isinstance(slots, bool) or slots < 1 or slots > 32):
        raise ValueError("slots must be between 1 and 32")
    if slotless:
        print_from = False  # an unsorted shelf can't feed the printer

    with conn:
        try:
            cursor = conn.execute(
                "INSERT INTO storage_groups (name, protection, sort, created_at, slotless, print_from, "
                "materials, required_for) VALUES (?, ?, "
                "(SELECT COALESCE(MAX(sort), 0) + 1 FROM storage_groups), ?, ?, ?, ?, ?)",
                (name, protection, _now(), int(bool(slotless)), int(bool(print_from)),
                 _materials_text(materials), _materials_text(required_for)),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError("duplicate group name") from exc
        group_id = cursor.lastrowid

        if not slotless:
            for position in range(1, slots + 1):
                conn.execute(
                    "INSERT INTO storage_slots (group_id, name, position, protection, spool_id, created_at) "
                    "VALUES (?, ?, ?, NULL, NULL, ?)",
                    (group_id, str(position), position, _now()),
                )

    return _group_dict(conn, group_id)


def _new_group_slot(conn: sqlite3.Connection, group_id: int) -> int:
    row = conn.execute(
        "SELECT MAX(position) AS max_position FROM storage_slots WHERE group_id = ?",
        (group_id,),
    ).fetchone()
    position = (row["max_position"] or 0) + 1
    cursor = conn.execute(
        "INSERT INTO storage_slots (group_id, name, position, protection, spool_id, created_at) "
        "VALUES (?, ?, ?, NULL, NULL, ?)",
        (group_id, str(position), position, _now()),
    )
    return cursor.lastrowid


def add_group_slot(conn: sqlite3.Connection, group_id: int) -> dict:
    group = _group_row(conn, group_id)
    if group is None:
        raise ValueError("group not found")
    if group["slotless"]:
        raise ValueError("this group has no slots - spools just go in it")

    with conn:
        slot_id = _new_group_slot(conn, group_id)

    slot = conn.execute(f"SELECT {_SLOT_COLS} FROM storage_slots WHERE id = ?", (slot_id,)).fetchone()
    return _slot_dict(conn, slot, group, _feeding_id(conn))


def _rule_fields(protection=None, print_from=None, materials=None, required_for=None) -> dict:
    fields = {}
    if protection is not None:
        _check_protection(protection)
        fields["protection"] = protection
    if print_from is not None:
        fields["print_from"] = int(bool(print_from))
    if materials is not None:
        fields["materials"] = _materials_text(materials)
    if required_for is not None:
        fields["required_for"] = _materials_text(required_for)
    return fields


def reorder_groups(conn: sqlite3.Connection, ids: list[int]) -> None:
    """Set the order groups are shown in (Storage page, dashboard, pickers). Groups not listed
    keep their relative order after the listed ones."""
    existing = [row[0] for row in conn.execute("SELECT id FROM storage_groups ORDER BY sort, name")]
    unknown = [i for i in ids if i not in existing]
    if unknown:
        raise ValueError("group not found")
    order = list(dict.fromkeys(ids)) + [i for i in existing if i not in ids]
    with conn:
        for position, group_id in enumerate(order, start=1):
            conn.execute("UPDATE storage_groups SET sort = ? WHERE id = ?", (position, group_id))


def update_group(
    conn: sqlite3.Connection,
    group_id: int,
    name: str | None = None,
    protection: str | None = None,
    print_from: bool | None = None,
    materials=None,
    required_for=None,
) -> dict:
    fields = _rule_fields(protection, print_from, materials, required_for)
    if name is not None:
        fields["name"] = name

    if not fields:
        return _group_dict(conn, group_id)

    group = _group_row(conn, group_id)
    if group is None:
        raise ValueError("group not found")
    if group["slotless"] and fields.get("print_from"):
        raise ValueError("a group without slots can't be a print-from location")

    assignments = ", ".join(f"{key} = ?" for key in fields)
    values = list(fields.values()) + [group_id]

    with conn:
        try:
            conn.execute(f"UPDATE storage_groups SET {assignments} WHERE id = ?", values)
        except sqlite3.IntegrityError as exc:
            raise ValueError("duplicate group name") from exc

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


def create_slot(
    conn: sqlite3.Connection,
    name: str,
    protection: str = "exposed",
    print_from: bool = False,
    materials=None,
    required_for=None,
) -> dict:
    _check_protection(protection)
    with conn:
        cursor = conn.execute(
            "INSERT INTO storage_slots (group_id, name, position, protection, spool_id, created_at, "
            "print_from, materials, required_for) VALUES (NULL, ?, 0, ?, NULL, ?, ?, ?, ?)",
            (name, protection, _now(), int(bool(print_from)), _materials_text(materials),
             _materials_text(required_for)),
        )
        slot_id = cursor.lastrowid

    return _slot_with_group_context(conn, slot_id)


def _slot_with_group_context(conn: sqlite3.Connection, slot_id: int) -> dict:
    slot = conn.execute(f"SELECT {_SLOT_COLS} FROM storage_slots WHERE id = ?", (slot_id,)).fetchone()
    if slot is None:
        raise ValueError("slot not found")
    return _slot_dict(conn, slot, _group_row(conn, slot["group_id"]), _feeding_id(conn))


def update_slot(
    conn: sqlite3.Connection,
    slot_id: int,
    name: str | None = None,
    protection: str | None = None,
    print_from: bool | None = None,
    materials=None,
    required_for=None,
) -> dict:
    fields = _rule_fields(protection, print_from, materials, required_for)
    if name is not None:
        fields["name"] = name

    if not fields:
        return _slot_with_group_context(conn, slot_id)

    assignments = ", ".join(f"{key} = ?" for key in fields)
    values = list(fields.values()) + [slot_id]

    with conn:
        cursor = conn.execute(f"UPDATE storage_slots SET {assignments} WHERE id = ?", values)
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
    groups = [
        _group_dict(conn, group["id"])
        for group in conn.execute("SELECT id FROM storage_groups ORDER BY sort, name")
    ]
    feeding_id = _feeding_id(conn)
    standalone = [
        _slot_dict(conn, row, None, feeding_id)
        for row in conn.execute(
            f"SELECT {_SLOT_COLS} FROM storage_slots WHERE group_id IS NULL ORDER BY name"
        )
    ]
    return {"groups": groups, "standalone": standalone, "cfs": cfs_places(conn), "feeding_spool_id": feeding_id}


def _storage_place(conn: sqlite3.Connection, spool_id: int) -> dict | None:
    row = conn.execute(f"SELECT {_SLOT_COLS} FROM storage_slots WHERE spool_id = ?", (spool_id,)).fetchone()
    if row is None:
        return None
    group = _group_row(conn, row["group_id"])
    return {
        "kind": "storage",
        "label": _slot_label(row, group),
        "slot_id": row["id"],
        "protection": _effective_protection(row, group["protection"] if group else None),
    }


def place_of(conn: sqlite3.Connection, spool_id: int) -> dict:
    """Where a spool is. A spool fed to the printer from storage (e.g. straight out of the S4
    dryer) keeps its storage place - `feeding` says it's the one on the printer."""
    feeding = _feeding_id(conn) == spool_id
    if inventory.get_spool(conn, spool_id) is None:
        return {"kind": "none", "label": "Unplaced", "slot_id": None, "protection": "exposed", "feeding": False}

    place = _storage_place(conn, spool_id)
    if place is not None:
        place["feeding"] = feeding
        if feeding:
            place["label"] += " · feeding"
        return place

    if feeding:
        return {"kind": "printer", "label": "On printer", "slot_id": None, "protection": "exposed", "feeding": True}

    cfs = conn.execute(
        "SELECT slot_no FROM slots WHERE printer_id = 1 AND slot_no BETWEEN 1 AND 16 AND spool_id = ?",
        (spool_id,),
    ).fetchone()
    if cfs is not None:
        return {"kind": "cfs", "label": slot_label(cfs["slot_no"]), "slot_id": None, "slot_no": cfs["slot_no"],
                "protection": "sealed", "feeding": False}

    return {"kind": "none", "label": "Unplaced", "slot_id": None, "protection": "exposed", "feeding": False}


def _cleanup_slotless(conn: sqlite3.Connection) -> None:
    """Slotless groups (a shelf) keep one hidden slot row per spool - drop the empty ones."""
    conn.execute(
        "DELETE FROM storage_slots WHERE spool_id IS NULL AND group_id IN "
        "(SELECT id FROM storage_groups WHERE slotless = 1)"
    )


def _resolve_destination(conn: sqlite3.Connection, slot_id=None, group_id=None):
    """A storage slot id to put a spool in: an existing slot, or a new row in a slotless group."""
    if group_id is not None:
        group = _group_row(conn, group_id)
        if group is None:
            raise ValueError("group not found")
        if not group["slotless"]:
            raise ValueError("choose a slot in that group")
        return _new_group_slot(conn, group_id)
    if slot_id is not None:
        row = conn.execute("SELECT id FROM storage_slots WHERE id = ?", (slot_id,)).fetchone()
        if row is None:
            raise ValueError("unknown slot")
        return slot_id
    return None


def _set_feeding(conn: sqlite3.Connection, spool_id) -> None:
    cursor = conn.execute(
        "UPDATE slots SET spool_id = ? WHERE printer_id = 1 AND slot_no = 0", (spool_id,)
    )
    if cursor.rowcount == 0:
        conn.execute("INSERT INTO slots (printer_id, slot_no, spool_id) VALUES (1, 0, ?)", (spool_id,))


def move_spool(
    conn: sqlite3.Connection,
    spool_id: int,
    slot_id: int | None,
    now: datetime | None = None,
    group_id: int | None = None,
    cfs_slot: int | None = None,
) -> dict:
    """Move a spool to a storage slot (or a slotless group, a CFS slot, or nowhere). Moving
    into an occupied slot swaps: the other spool goes to this spool's old slot or CFS slot
    (or unplaced). A feeding spool keeps feeding - it was fed from wherever it physically is."""
    if inventory.get_spool(conn, spool_id) is None:
        raise ValueError("spool not found")
    if cfs_slot is not None:
        result = set_cfs_spool(conn, cfs_slot, spool_id, now)
        return {"spool": result["spool"], "swapped": result["swapped"]}

    moisture.update_spool(conn, spool_id, now)

    with conn:
        current = conn.execute("SELECT id FROM storage_slots WHERE spool_id = ?", (spool_id,)).fetchone()
        previous_id = current["id"] if current is not None else None
        previous_cfs = _cfs_slot_of(conn, spool_id) if previous_id is None else None

        target_id = _resolve_destination(conn, slot_id, group_id)
        other_id = None
        if target_id is not None:
            target = conn.execute("SELECT spool_id FROM storage_slots WHERE id = ?", (target_id,)).fetchone()
            other_id = target["spool_id"] if target["spool_id"] != spool_id else None
        if other_id is not None:
            moisture.update_spool(conn, other_id, now)

        conn.execute("UPDATE storage_slots SET spool_id = NULL WHERE spool_id = ?", (spool_id,))
        if other_id is not None:
            conn.execute("UPDATE storage_slots SET spool_id = NULL WHERE spool_id = ?", (other_id,))
            if previous_id is not None:
                conn.execute("UPDATE storage_slots SET spool_id = ? WHERE id = ?", (other_id, previous_id))
        if target_id is not None:
            conn.execute("UPDATE storage_slots SET spool_id = ? WHERE id = ?", (spool_id, target_id))
            # it left the CFS (the slot then asks which spool is in it, if the printer sees one)
            conn.execute(
                "UPDATE slots SET spool_id = NULL WHERE printer_id = 1 AND slot_no BETWEEN 1 AND 16"
                " AND spool_id = ?", (spool_id,))
            if other_id is not None and previous_cfs is not None:
                # swapped with the spool in that slot: it goes into the CFS slot this one left
                conn.execute(f"UPDATE slots SET spool_id = NULL WHERE {_CFS} AND spool_id = ?", (other_id,))
                _set_cfs_row(conn, previous_cfs, other_id)
        _cleanup_slotless(conn)

    return {
        "spool": inventory.get_spool(conn, spool_id),
        "swapped": inventory.get_spool(conn, other_id) if other_id is not None else None,
    }


def plan_bulk_move(conn: sqlite3.Connection, spool_ids: list[int], slot_id=None, group_id=None) -> list:
    """Where each spool goes when several are moved at once: [(spool_id, slot_id | None,
    group_id | None)]. Never swaps anyone out:
    - unplaced or a slotless group: every spool goes there;
    - a slot in a group with slots: spools already in that group stay put, the rest fill the
      group's empty slots starting at the chosen one (wrapping round);
    - a standalone slot: only one spool fits.
    Raises ValueError (nothing moved) if they don't fit."""
    ids = list(dict.fromkeys(int(i) for i in spool_ids))
    if not ids:
        raise ValueError("no spools chosen")
    for sid in ids:
        if inventory.get_spool(conn, sid) is None:
            raise ValueError("spool not found")
    if group_id is not None:
        group = _group_row(conn, group_id)
        if group is None:
            raise ValueError("group not found")
        if not group["slotless"]:
            raise ValueError("choose a slot in that group")
        return [(sid, None, group_id) for sid in ids]
    if slot_id is None:
        return [(sid, None, None) for sid in ids]

    start = conn.execute(f"SELECT {_SLOT_COLS} FROM storage_slots WHERE id = ?", (slot_id,)).fetchone()
    if start is None:
        raise ValueError("unknown slot")
    if start["group_id"] is None:
        if len(ids) > 1:
            raise ValueError("a standalone slot holds one spool - choose a group for several")
        return [(ids[0], slot_id, None)]

    slots = conn.execute(
        f"SELECT {_SLOT_COLS} FROM storage_slots WHERE group_id = ? ORDER BY position, id", (start["group_id"],)
    ).fetchall()
    i = next(n for n, s in enumerate(slots) if s["id"] == slot_id)
    ordered = slots[i:] + slots[:i]
    already = {s["spool_id"] for s in slots if s["spool_id"] in ids}
    to_place = [sid for sid in ids if sid not in already]
    free = [s["id"] for s in ordered if s["spool_id"] is None]
    if len(free) < len(to_place):
        name = _group_row(conn, start["group_id"])["name"]
        raise ValueError(f"{name} has {len(free)} empty slot(s) for {len(to_place)} spool(s)")
    return [(sid, free[n], None) for n, sid in enumerate(to_place)]


def bulk_move(conn: sqlite3.Connection, spool_ids: list[int], slot_id=None, group_id=None,
              now: datetime | None = None, cfs_slot: int | None = None) -> list[int]:
    """Move several spools (see plan_bulk_move). Returns the ids that moved."""
    if cfs_slot is not None:
        ids = list(dict.fromkeys(int(i) for i in spool_ids))
        if len(ids) != 1:
            raise ValueError("a CFS slot holds one spool - move them one at a time")
        move_spool(conn, ids[0], None, now=now, cfs_slot=cfs_slot)
        return ids
    plan = plan_bulk_move(conn, spool_ids, slot_id, group_id)
    for sid, target_slot, target_group in plan:
        move_spool(conn, sid, target_slot, now=now, group_id=target_group)
    return [sid for sid, _, _ in plan]


def _all_slot_rows(conn: sqlite3.Connection):
    rows = []
    for row in conn.execute(f"SELECT {_SLOT_COLS} FROM storage_slots ORDER BY group_id, position, id"):
        rows.append((row, _group_row(conn, row["group_id"])))
    return rows


def material_in(material: str, rule_list) -> bool:
    """A rule names a material family: "TPU" also covers "TPU-95A" / "TPU 95A", "PETG" covers
    "PETG-CF". "PLA" does not cover "PLA+" (a different material)."""
    material = " ".join(str(material or "").split()).upper()
    for rule in rule_list or []:
        if material == rule or material.startswith(rule + "-") or material.startswith(rule + " "):
            return True
    return False


def print_targets(conn: sqlite3.Connection, material: str) -> list[dict]:
    """Print-from slots a spool of this material may feed from. If any print-from location
    lists the material under 'required for', only those count (e.g. TPU -> TPU holder)."""
    material = " ".join(str(material or "").split()).upper()
    feeding_id = _feeding_id(conn)
    allowed, required = [], []
    for row, group in _all_slot_rows(conn):
        if group is not None and group["slotless"]:
            continue
        rules = _rules(row, group)
        if not rules["print_from"]:
            continue
        if material_in(material, rules["required_for"]):
            required.append(_slot_dict(conn, row, group, feeding_id))
        if not rules["materials"] or material_in(material, rules["materials"]):
            allowed.append(_slot_dict(conn, row, group, feeding_id))
    if required:
        return required
    return allowed


def any_print_from(conn: sqlite3.Connection) -> bool:
    return any(
        _rules(row, group)["print_from"]
        for row, group in _all_slot_rows(conn)
        if not (group is not None and group["slotless"])
    )


def place_options(conn: sqlite3.Connection) -> dict:
    """Everything the place picker shows: groups (with slots, or slotless) and standalone slots."""
    return list_storage(conn)


def set_feeding(conn: sqlite3.Connection, spool_id) -> None:
    """Mark this spool as the one on the printer (None = nothing feeding)."""
    with conn:
        _set_feeding(conn, spool_id)


def load_spool(
    conn: sqlite3.Connection,
    spool_id: int,
    target_slot_id: int | None = None,
    displaced: dict | None = None,
    now: datetime | None = None,
    feed: bool = True,
) -> dict:
    """Make this spool the one feeding the printer (only one at a time without a CFS).

    - In a print-from slot that allows its material (PLA in the S4): stays put, now feeding.
    - Otherwise it moves to an allowed print-from slot. More than one allowed -> returns
      status 'choose_target'. The target holds another spool -> returns 'choose_displaced'
      unless `displaced` says where that one goes: {"mode": "swap"} (to this spool's old
      place), {"mode": "slot", "id": n}, {"mode": "group", "id": n} (slotless group) or
      {"mode": "unplace"}.
    - No print-from locations set up at all: it just becomes the feeding spool, wherever it is.
    """
    spool = inventory.get_spool(conn, spool_id)
    if spool is None:
        raise ValueError("spool not found")
    material = spool.get("material") or ""

    def loaded(moved: bool, displaced_spool=None) -> dict:
        return {"status": "loaded", "moved": moved, "spool": inventory.get_spool(conn, spool_id),
                "displaced": displaced_spool}

    if not any_print_from(conn):
        if feed:
            with conn:
                _set_feeding(conn, spool_id)
        return loaded(False)

    targets = print_targets(conn, material)
    if not targets:
        raise ValueError(f"no print-from location accepts {material or 'this material'} - "
                         "tick 'Print from here' and its materials on the Storage page")

    current = _storage_place(conn, spool_id)
    if target_slot_id is None and current is not None and any(t["id"] == current["slot_id"] for t in targets):
        moisture.update_spool(conn, spool_id, now)
        if feed:
            with conn:
                _set_feeding(conn, spool_id)
        return loaded(False)

    if target_slot_id is None:
        if len(targets) == 1:
            target_slot_id = targets[0]["id"]
        else:
            targets.sort(key=lambda t: t["spool"] is not None)  # empty slots first
            return {"status": "choose_target", "spool": spool, "options": targets}

    target = next((t for t in targets if t["id"] == target_slot_id), None)
    if target is None:
        raise ValueError(f"that slot can't feed {material or 'this material'}")

    occupant = target["spool"] if target["spool"] and target["spool"]["id"] != spool_id else None
    if occupant is not None and not displaced:
        return {"status": "choose_displaced", "spool": spool, "target": target, "occupant": occupant,
                "can_swap": current is not None, "places": place_options(conn)}

    moisture.update_spool(conn, spool_id, now)
    if occupant is not None:
        moisture.update_spool(conn, occupant["id"], now)

    with conn:
        if occupant is not None:
            mode = (displaced or {}).get("mode")
            dest = None
            if mode == "swap":
                if current is None:
                    raise ValueError("this spool has no place to swap into - choose where the other goes")
                dest = current["slot_id"]
            elif mode == "slot":
                dest = _resolve_destination(conn, slot_id=(displaced or {}).get("id"))
                busy = conn.execute("SELECT spool_id FROM storage_slots WHERE id = ?", (dest,)).fetchone()
                if busy["spool_id"] is not None and busy["spool_id"] not in (spool_id, occupant["id"]):
                    raise ValueError("that slot is taken")
            elif mode == "group":
                dest = _resolve_destination(conn, group_id=(displaced or {}).get("id"))
            elif mode != "unplace":
                raise ValueError("say where the spool being replaced goes")
            conn.execute("UPDATE storage_slots SET spool_id = NULL WHERE spool_id = ?", (occupant["id"],))
            conn.execute("UPDATE storage_slots SET spool_id = NULL WHERE spool_id = ?", (spool_id,))
            if dest is not None:
                conn.execute("UPDATE storage_slots SET spool_id = ? WHERE id = ?", (occupant["id"], dest))
        else:
            conn.execute("UPDATE storage_slots SET spool_id = NULL WHERE spool_id = ?", (spool_id,))
        conn.execute("UPDATE storage_slots SET spool_id = ? WHERE id = ?", (spool_id, target_slot_id))
        _cleanup_slotless(conn)
        if feed:
            _set_feeding(conn, spool_id)

    return loaded(True, inventory.get_spool(conn, occupant["id"]) if occupant else None)


def unload_spool(
    conn: sqlite3.Connection,
    spool_id: int,
    slot_id: int | None = None,
    now: datetime | None = None,
) -> dict:
    """Stop feeding. The spool stays where it physically is (slot_id is ignored - use move)."""
    if inventory.get_spool(conn, spool_id) is None:
        raise ValueError("spool not found")
    moisture.update_spool(conn, spool_id, now)
    with conn:
        conn.execute(
            "UPDATE slots SET spool_id = NULL WHERE printer_id = 1 AND slot_no = 0 AND spool_id = ?",
            (spool_id,),
        )
    return inventory.get_spool(conn, spool_id)


# ---- the CFS: a spool is in one place only -------------------------------------------------
# A CFS slot (1-16 in `slots`) is a place like a storage slot. Putting a spool in one takes it
# out of its storage slot and any other CFS slot; the spool it replaces goes to the place the
# new one came from (a swap). Taken out with nowhere to go, it's remembered on the slot
# (left_spool_id) so the next spool put in - by hand or seen by the printer - still swaps.

_CFS = "printer_id = 1 AND slot_no BETWEEN 1 AND 16"


def _cfs_row(conn: sqlite3.Connection, slot_no: int):
    return conn.execute("SELECT * FROM slots WHERE printer_id = 1 AND slot_no = ?", (slot_no,)).fetchone()


def _cfs_slot_of(conn: sqlite3.Connection, spool_id: int, other_than: int = 0):
    row = conn.execute(
        f"SELECT slot_no FROM slots WHERE {_CFS} AND spool_id = ? AND slot_no != ? ORDER BY slot_no",
        (spool_id, other_than),
    ).fetchone()
    return row["slot_no"] if row is not None else None


def _placed(conn: sqlite3.Connection, spool_id: int, ignore_cfs: int = 0) -> bool:
    if conn.execute("SELECT 1 FROM storage_slots WHERE spool_id = ?", (spool_id,)).fetchone():
        return True
    return _cfs_slot_of(conn, spool_id, ignore_cfs) is not None


def _set_cfs_row(conn: sqlite3.Connection, slot_no: int, spool_id) -> None:
    """Write a CFS slot's spool. What the printer reported (tag/material/colour) is kept, so the
    watcher doesn't take it as a new reading on its next poll and throw the choice away."""
    row = _cfs_row(conn, slot_no)
    if row is None:
        conn.execute(
            "INSERT INTO slots (printer_id, slot_no, spool_id, present, material_code, colour_hex,"
            " tag_seen, updated_at) VALUES (1, ?, ?, ?, '', '', '', ?)",
            (slot_no, spool_id, 1 if spool_id is not None else 0, _now()),
        )
    elif row["tag_seen"]:
        present = 1 if spool_id is not None else (1 if row["present"] else 0)
        conn.execute(
            "UPDATE slots SET spool_id = ?, present = ?, updated_at = ? WHERE printer_id = 1 AND slot_no = ?",
            (spool_id, present, _now(), slot_no),
        )
    else:
        conn.execute(
            "UPDATE slots SET spool_id = ?, present = ?, material_code = '', colour_hex = '', tag_seen = '',"
            " updated_at = ? WHERE printer_id = 1 AND slot_no = ?",
            (spool_id, 1 if spool_id is not None else 0, _now(), slot_no),
        )


def _take_out_elsewhere(conn: sqlite3.Connection, spool_id: int, slot_no: int) -> None:
    """The spool is going into CFS slot slot_no: out of storage and every other CFS slot."""
    conn.execute("UPDATE storage_slots SET spool_id = NULL WHERE spool_id = ?", (spool_id,))
    conn.execute(
        f"UPDATE slots SET spool_id = NULL, present = CASE WHEN tag_seen != '' THEN present ELSE 0 END,"
        f" updated_at = ? WHERE {_CFS} AND spool_id = ? AND slot_no != ?",
        (_now(), spool_id, slot_no),
    )
    conn.execute(f"UPDATE slots SET left_spool_id = NULL WHERE {_CFS} AND left_spool_id = ?", (spool_id,))


def settle_cfs(conn: sqlite3.Connection, slot_no: int, spool_id, now: datetime | None = None) -> dict:
    """Bookkeeping for CFS slot slot_no now holding spool_id (None = empty or a spool we don't
    know): spool_id leaves every other place, and the spool it replaces (or the last one taken
    out of this slot) goes where spool_id came from. Doesn't write slot_no's own spool - the
    caller does (the watcher with the printer's reading, set_cfs_spool by hand). No commit.
    Returns {"swapped": spool id | None, "to": label | None}."""
    row = _cfs_row(conn, slot_no)
    old = row["spool_id"] if row is not None else None
    left = row["left_spool_id"] if row is not None and "left_spool_id" in row.keys() else None
    if spool_id is not None and old == spool_id:
        _take_out_elsewhere(conn, spool_id, slot_no)  # in case it was left somewhere else too
        _cleanup_slotless(conn)
        return {"swapped": None, "to": None}

    out = old if old is not None else left
    if out == spool_id:
        out = None
    came_from_storage = came_from_cfs = None
    if spool_id is not None:
        came_from_storage = conn.execute(
            f"SELECT {_SLOT_COLS} FROM storage_slots WHERE spool_id = ?", (spool_id,)).fetchone()
        came_from_cfs = _cfs_slot_of(conn, spool_id, slot_no)
        moisture.update_spool(conn, spool_id, now)
        _take_out_elsewhere(conn, spool_id, slot_no)

    to, keep_left = None, None
    if out is not None and inventory.get_spool(conn, out) is not None and not _placed(conn, out, slot_no):
        if spool_id is not None and came_from_storage is not None:
            moisture.update_spool(conn, out, now)
            conn.execute("UPDATE storage_slots SET spool_id = ? WHERE id = ?", (out, came_from_storage["id"]))
            to = _slot_label(came_from_storage, _group_row(conn, came_from_storage["group_id"]))
        elif spool_id is not None and came_from_cfs is not None:
            _set_cfs_row(conn, came_from_cfs, out)
            to = "CFS " + slot_label(came_from_cfs)
        else:
            keep_left = out
    if row is not None:
        conn.execute("UPDATE slots SET left_spool_id = ? WHERE printer_id = 1 AND slot_no = ?",
                     (keep_left, slot_no))
    _cleanup_slotless(conn)
    return {"swapped": out if to else None, "to": to}


def set_cfs_spool(conn: sqlite3.Connection, slot_no: int, spool_id, now: datetime | None = None) -> dict:
    """Say which spool is in a CFS slot (None = take it out: it goes to Unplaced). See settle_cfs."""
    if not 1 <= int(slot_no) <= 16:
        raise ValueError("not a CFS slot")
    if spool_id is not None and inventory.get_spool(conn, spool_id) is None:
        raise ValueError("spool not found")
    with conn:
        result = settle_cfs(conn, slot_no, spool_id, now)
        _set_cfs_row(conn, slot_no, spool_id)
        if spool_id is not None:  # in the CFS now, so not on the side holder
            conn.execute("UPDATE slots SET spool_id = NULL WHERE printer_id = 1 AND slot_no = 0 AND spool_id = ?",
                         (spool_id,))
    return {
        "spool": inventory.get_spool(conn, spool_id) if spool_id is not None else None,
        "swapped": inventory.get_spool(conn, result["swapped"]) if result["swapped"] is not None else None,
        "swapped_to": result["to"],
    }


def cfs_places(conn: sqlite3.Connection) -> list[dict]:
    """The CFS slots the printer has reported, for the place pickers."""
    out = []
    for row in conn.execute(f"SELECT slot_no, spool_id, present FROM slots WHERE {_CFS} ORDER BY slot_no"):
        spool = inventory.get_spool(conn, row["spool_id"]) if row["spool_id"] is not None else None
        out.append({"slot_no": row["slot_no"], "label": "CFS · " + slot_label(row["slot_no"]),
                    "present": bool(row["present"]), "spool": spool})
    return out


def fix_double_places(conn: sqlite3.Connection) -> list[int]:
    """Repair a spool shown in two places (before 3 Dec 2026 a spool the printer found in a CFS
    slot kept its storage slot too). The CFS wins - the printer sees it there - and a spool in
    two CFS slots keeps the one updated last. Returns the spool ids fixed."""
    fixed = []
    with conn:
        rows = conn.execute(
            f"SELECT slot_no, spool_id FROM slots WHERE {_CFS} AND spool_id IS NOT NULL"
            " ORDER BY COALESCE(updated_at, '') DESC, slot_no").fetchall()
        seen = set()
        for row in rows:
            sid = row["spool_id"]
            if sid in seen:
                conn.execute(
                    "UPDATE slots SET spool_id = NULL, present = CASE WHEN tag_seen != '' THEN present ELSE 0 END"
                    " WHERE printer_id = 1 AND slot_no = ?", (row["slot_no"],))
                fixed.append(sid)
                continue
            seen.add(sid)
            if conn.execute("UPDATE storage_slots SET spool_id = NULL WHERE spool_id = ?", (sid,)).rowcount:
                fixed.append(sid)
        if fixed:
            _cleanup_slotless(conn)
    return sorted(set(fixed))
