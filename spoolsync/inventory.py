from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime

_SPOOL_FIELDS = (
    "id",
    "preset_id",
    "preset_name",
    "brand",
    "material",
    "colour_hex",
    "colour_name",
    "remaining_g",
    "initial_g",
    "full_g",
    "low_threshold_g",
    "tag_uid",
    "location",
    "notes",
    "archived",
    "opened_at",
    "created_at",
    "empty_spool_g",
    "empty_spool_custom",
    "finish",
    "colour_style",
    "colour_hexes",
    "nozzle_temp",
    "bed_temp",
    "colour_settings",
    "colour_orca",
)

# Finishes the UI can draw over the colour swatch. A spool's own value wins; otherwise it's
# guessed from the preset name ("Generic PLA Matt" -> matte).
FINISHES = ("", "matte", "silk", "transparent", "glow", "marble", "sparkle", "metallic",
            "wood", "carbon")
# Multi-colour styles (separate from the finish: a silk filament can be two-tone).
COLOUR_STYLES = ("", "dual", "gradient", "multi")
MAX_COLOURS = 6
_STYLE_WORDS = (("rainbow", "multi"), ("multicolo", "multi"), ("gradient", "gradient"),
                ("dual", "dual"), ("two-tone", "dual"), ("two tone", "dual"), ("tri-colo", "dual"),
                ("tri colo", "dual"))
_FINISH_WORDS = (
    ("silk", "silk"), ("matte", "matte"), ("matt", "matte"), ("transparent", "transparent"),
    ("translucent", "transparent"), ("clear", "transparent"), ("glow", "glow"),
    ("marble", "marble"), ("sparkle", "sparkle"), ("glitter", "sparkle"), ("galaxy", "sparkle"),
    ("metal", "metallic"), ("wood", "wood"), ("-cf", "carbon"), (" cf", "carbon"),
    ("carbon", "carbon"),
)


def nice_name(colour_name: str, material: str, finish: str, brand: str) -> str:
    """How a spool is named everywhere: colour, material, finish, then the brand -
    "Cherry Red PLA Matte · Sunlu". The finish is left out when the colour name already says it
    ("Silk Silver PLA", not "Silk Silver PLA Silk")."""
    colour = " ".join((colour_name or "").split())
    finish = (finish or "").strip()
    words = [colour, (material or "").strip()]
    if finish and finish.lower() not in colour.lower():
        words.append(finish[:1].upper() + finish[1:])
    name = " ".join(w for w in words if w)
    brand = (brand or "").strip()
    return f"{name} · {brand}" if name and brand else (name or brand)


def guess_style(*names: str) -> str:
    text = " ".join(n for n in names if n).lower()
    for word, style in _STYLE_WORDS:
        if word in text:
            return style
    return ""


def check_colours(style, hexes, first_hex=None) -> tuple[str, str]:
    """Validated (style, "#AAAAAA,#BBBBBB") for storage. hexes: list or comma string; a
    solid colour stores no list. 'rainbow' is accepted for multi."""
    style = (style or "").strip().lower()
    if style == "rainbow":
        style = "multi"
    if style not in COLOUR_STYLES:
        raise ValueError("colour_style")
    if isinstance(hexes, str):
        hexes = [h for h in hexes.split(",") if h.strip()]
    hexes = [str(h).strip().upper() for h in (hexes or [])]
    if first_hex and (not hexes or hexes[0] != str(first_hex).upper()):
        hexes = [str(first_hex).upper()] + [h for h in hexes if h != str(first_hex).upper()]
    for h in hexes:
        if not re.fullmatch(r"#[0-9A-F]{6}", h):
            raise ValueError("colour_hexes")
    if len(hexes) > MAX_COLOURS:
        raise ValueError(f"at most {MAX_COLOURS} colours")
    if not style:
        return "", ""
    if style in ("dual", "gradient") and len(hexes) < 2:
        raise ValueError("two-tone and gradient need at least 2 colours")
    return style, ",".join(hexes)


def guess_finish(*names: str) -> str:
    text = " ".join(n for n in names if n).lower()
    for word, finish in _FINISH_WORDS:
        if word in text:
            return finish
    return ""

_SPOOL_SELECT = """
    SELECT
        s.id,
        s.preset_id,
        p.name AS preset_name,
        p.brand,
        p.material,
        s.colour_hex,
        s.colour_name,
        s.remaining_g,
        s.initial_g,
        p.net_weight_g AS full_g,
        s.low_threshold_g,
        s.tag_uid,
        s.location,
        s.notes,
        s.archived,
        s.opened_at,
        s.created_at,
        COALESCE(s.empty_spool_g, p.spool_weight_g) AS empty_spool_g,
        s.empty_spool_g IS NOT NULL AS empty_spool_custom,
        s.finish,
        s.colour_style,
        s.colour_hexes,
        COALESCE(ct.nozzle_temp, p.nozzle_temp) AS nozzle_temp,
        COALESCE(ct.bed_temp, p.bed_temp) AS bed_temp,
        ct.id IS NOT NULL AS colour_settings,
        ct.orca AS colour_orca
    FROM spools AS s
    JOIN presets AS p ON s.preset_id = p.id
    LEFT JOIN preset_colour_temps AS ct ON ct.preset_id = s.preset_id
        AND ct.colour_hex = UPPER(s.colour_hex) AND ct.colour_name = LOWER(TRIM(s.colour_name))
"""

_PRESET_COLUMNS = (
    "name",
    "brand",
    "material",
    "colour_hex",
    "density_g_cm3",
    "diameter_mm",
    "net_weight_g",
    "spool_weight_g",
    "nozzle_temp",
    "bed_temp",
    "cfs_material_code",
    "cfs_vendor_code",
    "cfs_verified",
    "moisture_rate",
    "catalog_key",
    "orca",
    "dry_hours",
)


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _spool_dict(row) -> dict:
    if not hasattr(row, "keys"):
        row = dict(zip(_SPOOL_FIELDS, row))

    remaining_raw = float(row["remaining_g"])
    initial_raw = float(row["initial_g"])
    full_raw = float(row["full_g"])
    low_threshold_g = float(row["low_threshold_g"])

    remaining_g = round(remaining_raw, 1)
    initial_g = round(initial_raw, 1)
    full_g = round(full_raw, 1)
    percent = min(100, round(100 * remaining_raw / full_raw)) if full_raw else 0

    preset_name = row["preset_name"] or ""
    colour_name = row["colour_name"] or ""

    return {
        "id": row["id"],
        "preset_id": row["preset_id"],
        "preset_name": preset_name,
        "brand": row["brand"],
        "material": row["material"],
        "colour_hex": row["colour_hex"],
        "colour_name": colour_name,
        "label": nice_name(colour_name, row["material"],
                           (row["finish"] or "") or guess_finish(preset_name, colour_name), row["brand"])
        or preset_name,
        "remaining_g": remaining_g,
        "initial_g": initial_g,
        "full_g": full_g,
        "percent": percent,
        "low": remaining_raw <= low_threshold_g,
        "low_threshold_g": low_threshold_g,
        "tag_uid": row["tag_uid"],
        "serial": f"{row['id']:06d}",
        "location": row["location"],
        "notes": row["notes"],
        "archived": bool(row["archived"]),
        "opened_at": row["opened_at"],
        "created_at": row["created_at"],
        # weight of the empty spool: this spool's own value if set (weigh dialog), else the preset's
        "empty_spool_g": round(float(row["empty_spool_g"] or 0), 1),
        "empty_spool_custom": bool(row["empty_spool_custom"]),
        "finish": (row["finish"] or "") or guess_finish(preset_name, colour_name),
        "finish_custom": bool(row["finish"]),
        # multi-colour: style '' / dual / gradient / multi; colours = every hex, first = colour_hex
        "colour_style": row["colour_style"] or guess_style(colour_name),
        "colours": [h for h in (row["colour_hexes"] or "").split(",") if h] or [row["colour_hex"]],
        # the colour's own temps if the preset sets any for it, else the preset's
        "nozzle_temp": row["nozzle_temp"],
        "bed_temp": row["bed_temp"],
        # True when the preset has its own settings for this spool's colour; colour_orca = the
        # Orca settings that colour overrides (on top of the preset's)
        "colour_settings": bool(row["colour_settings"]),
        "colour_orca": _colour_orca(row["colour_orca"]),
    }


def _normalize_preset(row, cursor: sqlite3.Cursor | None = None) -> dict | None:
    if row is None:
        return None
    if hasattr(row, "keys"):
        data = dict(row)
    else:
        columns = [description[0] for description in cursor.description]
        data = dict(zip(columns, row))
    if "cfs_verified" in data:
        data["cfs_verified"] = bool(data["cfs_verified"])
    if "cfs_material_code" in data:
        from .cfs_codes import effective

        data["cfs"] = effective(data)
    if "orca" in data:
        from .orca import parse_tuning

        try:
            data["orca"] = parse_tuning(data["orca"])
        except ValueError:
            data["orca"] = {}
    return data


def _preset_dict(row, cursor: sqlite3.Cursor) -> dict | None:
    return _normalize_preset(row, cursor)


def list_presets(conn: sqlite3.Connection) -> list[dict]:
    cursor = conn.execute("SELECT * FROM presets ORDER BY id")
    rows = cursor.fetchall()
    return [_normalize_preset(row, cursor) for row in rows]


def get_preset(conn: sqlite3.Connection, preset_id: int) -> dict | None:
    cursor = conn.execute("SELECT * FROM presets WHERE id = ?", (preset_id,))
    return _preset_dict(cursor.fetchone(), cursor)


def create_preset(conn: sqlite3.Connection, data: dict) -> dict:
    values: dict = {}
    for column in _PRESET_COLUMNS:
        if column in data and data[column] is not None:
            values[column] = data[column]

    if "orca" in values:
        from .orca import parse_tuning
        import json as _json

        values["orca"] = _json.dumps(parse_tuning(values["orca"]))
    values.setdefault("colour_hex", "#FFFFFF")
    values.setdefault("density_g_cm3", 1.24)
    values.setdefault("diameter_mm", 1.75)
    values.setdefault("net_weight_g", 1000)
    values.setdefault("spool_weight_g", 200)
    for key in ("name", "brand", "material"):
        if not str(values.get(key) or "").strip():
            raise ValueError(f"{key} is required")
    values.setdefault("cfs_material_code", "")
    values.setdefault("cfs_vendor_code", "")
    values.setdefault("cfs_verified", 0)
    values["cfs_verified"] = int(bool(values["cfs_verified"]))
    if "dry_hours" in values:
        values["dry_hours"] = _check_dry_hours(values["dry_hours"])

    columns = ", ".join(values)
    placeholders = ", ".join("?" for _ in values)

    with conn:
        cursor = conn.execute(
            f"INSERT INTO presets ({columns}) VALUES ({placeholders})",
            tuple(values.values()),
        )

    return get_preset(conn, cursor.lastrowid)


def update_preset_codes(conn: sqlite3.Connection, preset_id: int, fields: dict) -> dict:
    preset = get_preset(conn, preset_id)
    if preset is None:
        raise ValueError("unknown preset")

    invalid = set(fields) - {"cfs_material_code", "cfs_vendor_code", "cfs_verified", "moisture_rate"}
    if invalid:
        raise ValueError(f"invalid field: {sorted(invalid)[0]}")

    updates: dict = {}

    if "cfs_material_code" in fields:
        value = fields["cfs_material_code"]
        if not isinstance(value, str) or (value != "" and re.fullmatch(r"[0-9A-Z]{6}", value) is None):
            raise ValueError("cfs_material_code")
        updates["cfs_material_code"] = value

    if "cfs_vendor_code" in fields:
        value = fields["cfs_vendor_code"]
        if not isinstance(value, str) or (value != "" and re.fullmatch(r"[0-9A-Z]{4}", value) is None):
            raise ValueError("cfs_vendor_code")
        updates["cfs_vendor_code"] = value

    if "cfs_verified" in fields:
        value = fields["cfs_verified"]
        if isinstance(value, bool):
            updates["cfs_verified"] = int(value)
        elif value in (0, 1):
            updates["cfs_verified"] = int(value)
        else:
            raise ValueError("cfs_verified")

    if "moisture_rate" in fields:
        value = fields["moisture_rate"]
        if value is None:
            updates["moisture_rate"] = None
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            updates["moisture_rate"] = float(value)
        else:
            raise ValueError("moisture_rate")

    if updates:
        set_parts = ", ".join(f"{key} = ?" for key in updates)
        with conn:
            conn.execute(
                f"UPDATE presets SET {set_parts} WHERE id = ?",
                (*updates.values(), preset_id),
            )

    return get_preset(conn, preset_id)


def create_spool(
    conn: sqlite3.Connection,
    preset_id: int,
    colour_hex: str | None = None,
    colour_name: str = "",
    remaining_g: float | None = None,
    location: str = "",
    notes: str = "",
    low_threshold_g: float = 100,
    tag_uid: str | None = None,
    finish: str = "",
    colour_style: str = "",
    colour_hexes=None,
) -> dict:
    preset = get_preset(conn, preset_id)
    if preset is None:
        raise ValueError("unknown preset")

    if colour_hex is None:
        colour_hex = preset.get("colour_hex") or "#FFFFFF"
    if remaining_g is None:
        remaining_g = preset.get("net_weight_g")
    if remaining_g is None:
        remaining_g = 0
    if low_threshold_g is None:
        low_threshold_g = 100

    remaining_g = round(float(remaining_g), 1)
    now = _now()
    if (finish or "").strip().lower() == "rainbow":   # old finish -> multi-colour style
        finish, colour_style = "", colour_style or "multi"
    style, hexes = check_colours(colour_style, colour_hexes, colour_hex)

    with conn:
        cursor = conn.execute(
            """
            INSERT INTO spools (
                preset_id,
                colour_hex,
                colour_name,
                remaining_g,
                initial_g,
                low_threshold_g,
                tag_uid,
                location,
                notes,
                opened_at,
                created_at,
                finish,
                colour_style,
                colour_hexes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                preset_id,
                colour_hex,
                colour_name,
                remaining_g,
                remaining_g,
                low_threshold_g,
                tag_uid,
                location,
                notes,
                now,
                now,
                _check_finish(finish),
                style,
                hexes,
            ),
        )

    row = conn.execute(
        _SPOOL_SELECT + " WHERE s.id = ?",
        (cursor.lastrowid,),
    ).fetchone()
    return _spool_dict(row)


def _check_dry_hours(value):
    if value is None or value == "":
        return None
    try:
        hours = float(value)
    except (TypeError, ValueError):
        raise ValueError("dry_hours")
    if not 0.5 <= hours <= 48:
        raise ValueError("dry_hours must be 0.5-48")
    return hours


def _check_finish(value) -> str:
    value = (value or "").strip().lower()
    if value not in FINISHES:
        raise ValueError("finish")
    return value


_UPDATE_SPOOL_FIELDS = {
    "finish",
    "colour_style",
    "colour_hexes",
    "preset_id",
    "colour_hex",
    "colour_name",
    "location",
    "notes",
    "low_threshold_g",
    "tag_uid",
}


def _spool_row(conn: sqlite3.Connection, spool_id: int):
    return conn.execute(
        _SPOOL_SELECT + " WHERE s.id = ?",
        (spool_id,),
    ).fetchone()


def get_spool(conn: sqlite3.Connection, spool_id: int) -> dict | None:
    row = _spool_row(conn, spool_id)
    return _spool_dict(row) if row is not None else None


def get_spool_by_uid(conn: sqlite3.Connection, uid: str) -> dict | None:
    row = conn.execute(
        _SPOOL_SELECT + " WHERE s.archived = 0 AND upper(s.tag_uid) = upper(?)",
        (uid,),
    ).fetchone()
    return _spool_dict(row) if row is not None else None


def list_spools(
    conn: sqlite3.Connection,
    material: str | None = None,
    brand: str | None = None,
    low: bool = False,
    archived: bool = False,
    q: str | None = None,
) -> list[dict]:
    clauses: list[str] = []
    values: list = []

    if material is not None:
        clauses.append("p.material = ?")
        values.append(material)
    if brand is not None:
        clauses.append("p.brand = ?")
        values.append(brand)
    if low:
        clauses.append("s.remaining_g <= s.low_threshold_g")
    if archived:
        clauses.append("s.archived = 1")
    else:
        clauses.append("s.archived = 0")
    if q is not None:
        clauses.append(
            "TRIM(COALESCE(p.name, '') || ' ' || COALESCE(s.colour_name, '')) LIKE ?"
        )
        values.append(f"%{q}%")

    sql = _SPOOL_SELECT
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY s.id"

    rows = conn.execute(sql, values).fetchall()
    return [_spool_dict(row) for row in rows]


def _usage_has_filename(conn: sqlite3.Connection) -> bool:
    return any(
        row[1] == "filename"
        for row in conn.execute("PRAGMA table_info(usage)")
    )


def update_spool(conn: sqlite3.Connection, spool_id: int, fields: dict) -> dict:
    invalid = set(fields) - _UPDATE_SPOOL_FIELDS
    if invalid:
        raise ValueError(f"invalid field: {sorted(invalid)[0]}")

    row = _spool_row(conn, spool_id)
    if row is None:
        return None

    if str(fields.get("finish") or "").strip().lower() == "rainbow":
        fields = {**fields, "finish": "", "colour_style": fields.get("colour_style") or "multi"}
    if "finish" in fields:
        fields = {**fields, "finish": _check_finish(fields["finish"])}
    if "colour_style" in fields or "colour_hexes" in fields:
        first = fields.get("colour_hex") or row["colour_hex"]
        style, hexes = check_colours(fields.get("colour_style", row["colour_style"]),
                                     fields.get("colour_hexes", row["colour_hexes"]), first)
        fields = {**fields, "colour_style": style, "colour_hexes": hexes}
    elif "colour_hex" in fields and row["colour_style"]:
        # new main colour on a multi-colour spool: it replaces the first, the rest stay
        rest = [h for h in (row["colour_hexes"] or "").split(",") if h][1:]
        style, hexes = check_colours(row["colour_style"], [fields["colour_hex"], *rest])
        fields = {**fields, "colour_hexes": hexes}
    if "preset_id" in fields and get_preset(conn, fields["preset_id"]) is None:
        raise ValueError("unknown preset")

    set_parts = []
    values = []
    for field in sorted(_UPDATE_SPOOL_FIELDS):
        if field in fields:
            set_parts.append(f"{field} = ?")
            values.append(fields[field])

    if set_parts:
        values.append(spool_id)
        with conn:
            if fields.get("tag_uid"):
                # A tag belongs to one spool. A reused tag (written again for another spool) must stop
                # opening the spool it was linked to before.
                conn.execute(
                    "UPDATE spools SET tag_uid = NULL WHERE upper(tag_uid) = upper(?) AND id != ?",
                    (fields["tag_uid"], spool_id),
                )
            conn.execute(
                f"UPDATE spools SET {', '.join(set_parts)} WHERE id = ?",
                values,
            )

    row = _spool_row(conn, spool_id)
    return _spool_dict(row) if row is not None else None


def archive_spool(conn: sqlite3.Connection, spool_id: int) -> dict:
    row = _spool_row(conn, spool_id)
    if row is None:
        return None

    with conn:
        conn.execute(
            "UPDATE spools SET archived = 1 WHERE id = ?",
            (spool_id,),
        )
        conn.execute(
            "DELETE FROM slots WHERE spool_id = ?",
            (spool_id,),
        )

    row = _spool_row(conn, spool_id)
    return _spool_dict(row) if row is not None else None


def unarchive_spool(conn: sqlite3.Connection, spool_id: int) -> dict | None:
    if _spool_row(conn, spool_id) is None:
        return None
    with conn:
        conn.execute("UPDATE spools SET archived = 0 WHERE id = ?", (spool_id,))
    return get_spool(conn, spool_id)


def delete_spool(conn: sqlite3.Connection, spool_id: int) -> bool:
    """Remove a spool for good, with its usage history and wherever it was placed."""
    if _spool_row(conn, spool_id) is None:
        return False
    with conn:
        conn.execute("DELETE FROM usage WHERE spool_id = ?", (spool_id,))
        conn.execute("UPDATE slots SET spool_id = NULL WHERE spool_id = ?", (spool_id,))
        conn.execute("UPDATE storage_slots SET spool_id = NULL WHERE spool_id = ?", (spool_id,))
        conn.execute(
            "DELETE FROM storage_slots WHERE spool_id IS NULL AND group_id IN "
            "(SELECT id FROM storage_groups WHERE slotless = 1)"
        )
        conn.execute("DELETE FROM spools WHERE id = ?", (spool_id,))
    return True


def clone_spool(conn: sqlite3.Connection, spool_id: int) -> dict | None:
    """A fresh, full copy of a spool: same preset, colour, finish, notes and low threshold."""
    row = conn.execute(
        "SELECT preset_id, colour_hex, colour_name, notes, low_threshold_g, finish, empty_spool_g, "
        "colour_style, colour_hexes FROM spools WHERE id = ?",
        (spool_id,),
    ).fetchone()
    if row is None:
        return None
    new = create_spool(
        conn, row[0], colour_hex=row[1], colour_name=row[2] or "", notes=row[3] or "",
        low_threshold_g=row[4], finish=row[5] or "", colour_style=row[7] or "", colour_hexes=row[8] or "",
    )
    if row[6] is not None:
        with conn:
            conn.execute("UPDATE spools SET empty_spool_g = ? WHERE id = ?", (row[6], new["id"]))
        new = get_spool(conn, new["id"])
    return new


def update_preset(conn: sqlite3.Connection, preset_id: int, fields: dict) -> dict:
    """Edit any preset field. CFS codes keep their format checks."""
    if get_preset(conn, preset_id) is None:
        raise ValueError("unknown preset")
    codes = {k: v for k, v in fields.items()
             if k in ("cfs_material_code", "cfs_vendor_code", "cfs_verified", "moisture_rate")}
    other = {k: v for k, v in fields.items() if k not in codes}
    invalid = set(other) - set(_PRESET_COLUMNS)
    if invalid:
        raise ValueError(f"invalid field: {sorted(invalid)[0]}")
    for key in ("name", "brand", "material"):
        if key in other and not str(other[key] or "").strip():
            raise ValueError(f"{key} is required")
    if "orca" in other:
        from .orca import parse_tuning
        import json as _json

        other["orca"] = _json.dumps(parse_tuning(other["orca"] or {}))
    if "dry_hours" in other:
        other["dry_hours"] = _check_dry_hours(other["dry_hours"])
    if "colour_hex" in other and not re.fullmatch(r"#[0-9A-Fa-f]{6}", str(other["colour_hex"] or "")):
        raise ValueError("colour_hex")
    if codes:
        update_preset_codes(conn, preset_id, codes)
    if other:
        cols = sorted(other)
        with conn:
            conn.execute(
                f"UPDATE presets SET {', '.join(c + ' = ?' for c in cols)} WHERE id = ?",
                (*[other[c] for c in cols], preset_id),
            )
    return get_preset(conn, preset_id)


def list_user_colours(conn: sqlite3.Connection, preset_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT id, name, hex, finish, style, hexes FROM preset_colours WHERE preset_id = ? ORDER BY name COLLATE NOCASE",
        (preset_id,),
    ).fetchall()
    return [{"id": r[0], "name": r[1], "hex": r[2], "finish": r[3], "style": r[4] or "",
             "hexes": [h for h in (r[5] or "").split(",") if h] or [r[2]], "source": "user"} for r in rows]


def add_user_colour(conn: sqlite3.Connection, preset_id: int, name: str, hex_: str, finish: str = "",
                    style: str = "", hexes=None) -> dict:
    if get_preset(conn, preset_id) is None:
        raise ValueError("unknown preset")
    name = " ".join((name or "").split())
    if not name:
        raise ValueError("colour name is required")
    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", hex_ or ""):
        raise ValueError("colour_hex")
    if (finish or "").strip().lower() == "rainbow":
        finish, style = "", style or "multi"
    finish = _check_finish(finish)
    style, hexes_s = check_colours(style, hexes, hex_)
    existing = conn.execute(
        "SELECT id FROM preset_colours WHERE preset_id = ? AND lower(name) = lower(?)", (preset_id, name)
    ).fetchone()
    with conn:
        if existing:
            conn.execute("UPDATE preset_colours SET hex = ?, finish = ?, style = ?, hexes = ? WHERE id = ?",
                         (hex_.upper(), finish, style, hexes_s, existing[0]))
            cid = existing[0]
        else:
            cid = conn.execute(
                "INSERT INTO preset_colours (preset_id, name, hex, finish, style, hexes, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (preset_id, name, hex_.upper(), finish, style, hexes_s, _now()),
            ).lastrowid
    return {"id": cid, "name": name, "hex": hex_.upper(), "finish": finish, "style": style,
            "hexes": hexes_s.split(",") if hexes_s else [hex_.upper()], "source": "user"}


def delete_user_colour(conn: sqlite3.Connection, preset_id: int, colour_id: int) -> bool:
    with conn:
        cur = conn.execute("DELETE FROM preset_colours WHERE id = ? AND preset_id = ?", (colour_id, preset_id))
    return cur.rowcount > 0


def preset_spool_count(conn: sqlite3.Connection, preset_id: int) -> int:
    return conn.execute("SELECT COUNT(*) FROM spools WHERE preset_id = ?", (preset_id,)).fetchone()[0]


def delete_preset(conn: sqlite3.Connection, preset_id: int) -> None:
    if get_preset(conn, preset_id) is None:
        raise ValueError("unknown preset")
    if preset_spool_count(conn, preset_id):
        raise ValueError("in use")
    with conn:
        conn.execute("DELETE FROM preset_colours WHERE preset_id = ?", (preset_id,))
        conn.execute("DELETE FROM presets WHERE id = ?", (preset_id,))


def apply_usage(
    conn: sqlite3.Connection,
    spool_id: int,
    grams,
    source: str,
    print_id: int | None = None,
    slot_no: int | None = None,
    archive_at_g: float = 5.0,
) -> dict:
    with conn:
        current_row = conn.execute(
            "SELECT remaining_g FROM spools WHERE id = ?",
            (spool_id,),
        ).fetchone()
        if current_row is None:
            return None

        current_remaining = float(current_row[0])
        new_remaining = max(0, current_remaining - float(grams))
        now = _now()

        if _usage_has_filename(conn):
            conn.execute(
                """
                INSERT INTO usage (
                    spool_id,
                    print_id,
                    filename,
                    slot_no,
                    grams,
                    source,
                    created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (spool_id, print_id, None, slot_no, grams, source, now),
            )
        else:
            conn.execute(
                """
                INSERT INTO usage (
                    spool_id,
                    print_id,
                    slot_no,
                    grams,
                    source,
                    created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (spool_id, print_id, slot_no, grams, source, now),
            )

        conn.execute(
            "UPDATE spools SET remaining_g = ? WHERE id = ?",
            (new_remaining, spool_id),
        )

        if new_remaining <= archive_at_g:
            conn.execute(
                "UPDATE spools SET archived = 1 WHERE id = ?",
                (spool_id,),
            )
            conn.execute(
                "DELETE FROM slots WHERE spool_id = ?",
                (spool_id,),
            )

    row = _spool_row(conn, spool_id)
    return _spool_dict(row) if row is not None else None


def weigh_in(conn: sqlite3.Connection, spool_id: int, gross_g, empty_spool_g=None,
             filament_only: bool = False) -> dict:
    """Set remaining filament from a scale reading.

    gross_g is spool + filament on the scale, minus the empty spool (this spool's own
    empty_spool_g if set, else the preset's spool_weight_g). Passing empty_spool_g also saves it
    for this spool. filament_only=True means the reading is the filament alone."""
    row = _spool_row(conn, spool_id)
    if row is None:
        return None

    gross = float(gross_g)
    if gross < 0:
        raise ValueError("weight must be 0 or more")
    if empty_spool_g is not None:
        empty_value = float(empty_spool_g)
        if empty_value < 0 or empty_value > 2000:
            raise ValueError("empty spool weight must be between 0 and 2000 g")
        with conn:
            conn.execute("UPDATE spools SET empty_spool_g = ? WHERE id = ?", (empty_value, spool_id))
        row = _spool_row(conn, spool_id)

    spool = _spool_dict(row)
    net = gross if filament_only else max(0.0, gross - spool["empty_spool_g"])
    delta = spool["remaining_g"] - net
    return apply_usage(conn, spool_id, delta, "manual")


def spool_usage(conn: sqlite3.Connection, spool_id: int, limit: int = 50) -> list[dict]:
    cursor = conn.execute(
        """
        SELECT
            u.id,
            u.print_id,
            p.filename,
            u.slot_no,
            u.grams,
            u.source,
            u.created_at
        FROM usage AS u
        LEFT JOIN prints AS p ON u.print_id = p.id
        WHERE u.spool_id = ?
        ORDER BY u.id DESC
        LIMIT ?
        """,
        (spool_id, limit),
    )
    rows = cursor.fetchall()
    if not rows:
        return []
    if hasattr(rows[0], "keys"):
        return [dict(row) for row in rows]
    columns = [description[0] for description in cursor.description]
    return [dict(zip(columns, row)) for row in rows]


# ---- temperatures per colour -----------------------------------------------------------------
def _colour_orca(value) -> dict:
    from .orca import parse_tuning
    try:
        out = parse_tuning(value or "{}")
    except ValueError:
        return {}
    out.pop("inherits", None)  # the base profile and notes stay the preset's
    out.pop("notes", None)
    return out


def colour_key(colour_hex, colour_name) -> tuple[str, str]:
    return (str(colour_hex or "").strip().upper(), " ".join(str(colour_name or "").split()).lower())


def colour_temps(conn: sqlite3.Connection, preset_id: int) -> list[dict]:
    """Every colour of this preset worth listing: colours of its spools (with counts) plus any
    with their own temps. nozzle_temp/bed_temp None = uses the preset's."""
    rows: dict[tuple, dict] = {}
    for r in conn.execute(
        "SELECT colour_hex, colour_name, archived FROM spools WHERE preset_id = ?", (preset_id,)
    ):
        key = colour_key(r["colour_hex"], r["colour_name"])
        e = rows.setdefault(key, {"colour_hex": key[0], "colour_name": (r["colour_name"] or "").strip(),
                                  "nozzle_temp": None, "bed_temp": None, "orca": {}, "spools": 0, "archived": 0})
        e["archived" if r["archived"] else "spools"] += 1
    for r in conn.execute(
        "SELECT colour_hex, colour_name, nozzle_temp, bed_temp, orca FROM preset_colour_temps WHERE preset_id = ?",
        (preset_id,),
    ):
        key = (r["colour_hex"], r["colour_name"])
        e = rows.setdefault(key, {"colour_hex": key[0], "colour_name": r["colour_name"],
                                  "spools": 0, "archived": 0})
        e["nozzle_temp"], e["bed_temp"] = r["nozzle_temp"], r["bed_temp"]
        e["orca"] = _colour_orca(r["orca"])
    return sorted(rows.values(), key=lambda e: (-e["spools"], e["colour_name"], e["colour_hex"]))


def set_colour_temps(conn: sqlite3.Connection, preset_id: int, entries: list[dict]) -> list[dict]:
    """Replace this preset's per-colour settings (temps + Orca settings). An entry that sets
    nothing is removed."""
    from .orca import parse_tuning
    if get_preset(conn, preset_id) is None:
        raise ValueError("unknown preset")
    with conn:
        conn.execute("DELETE FROM preset_colour_temps WHERE preset_id = ?", (preset_id,))
        for e in entries:
            hex_, name = colour_key(e.get("colour_hex"), e.get("colour_name"))
            if not re.fullmatch(r"#[0-9A-F]{6}", hex_):
                raise ValueError("bad colour " + hex_)
            nozzle = _temp(e.get("nozzle_temp"))
            bed = _temp(e.get("bed_temp"))
            orca = parse_tuning(e.get("orca") or {})
            orca.pop("inherits", None)
            orca.pop("notes", None)
            if nozzle is None and bed is None and not orca:
                continue
            conn.execute(
                "INSERT OR REPLACE INTO preset_colour_temps (preset_id, colour_hex, colour_name, nozzle_temp, bed_temp, orca) "
                "VALUES (?, ?, ?, ?, ?, ?)", (preset_id, hex_, name, nozzle, bed, json.dumps(orca) if orca else ""))
    return colour_temps(conn, preset_id)


def _temp(v):
    if v is None or v == "":
        return None
    t = int(round(float(v)))
    if not 0 <= t <= 500:
        raise ValueError("temperature out of range")
    return t
