from __future__ import annotations

import sqlite3
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict
from typing import Optional

import spoolsync.box as box
import spoolsync.config as config
import spoolsync.db as db
import spoolsync.inventory as inventory
import spoolsync.tagcodec as tagcodec
import spoolsync.usage as usage

router = APIRouter(prefix="/api")


async def get_conn(request: Request):
    conn = db.connect(request.app.state.db_path)
    try:
        yield conn
    finally:
        conn.close()


class SpoolCreate(BaseModel):
    model_config = ConfigDict(extra="allow")

    preset_id: int
    material: str = ""
    brand: str = ""
    colour_hex: str = ""
    diameter_mm: float = 1.75
    weight_g: float = 1000.0
    label: str = ""


class SpoolPatch(BaseModel):
    model_config = ConfigDict(extra="allow")

    preset_id: Optional[int] = None
    material: Optional[str] = None
    brand: Optional[str] = None
    colour_hex: Optional[str] = None
    diameter_mm: Optional[float] = None
    weight_g: Optional[float] = None
    label: Optional[str] = None
    archived: Optional[int] = None


class WeighBody(BaseModel):
    gross_g: float


class TagBody(BaseModel):
    uid: Optional[str] = None


class CheckBody(BaseModel):
    grams: list[float]


class SlotAssign(BaseModel):
    spool_id: Optional[int] = None


_CREATE_SPOOL_KEYS = {
    "colour_hex",
    "colour_name",
    "remaining_g",
    "location",
    "notes",
    "low_threshold_g",
    "tag_uid",
}

_UPDATE_SPOOL_KEYS = {
    "preset_id",
    "colour_hex",
    "colour_name",
    "location",
    "notes",
    "low_threshold_g",
    "tag_uid",
}


def _spool_or_404(conn, spool_id: int) -> dict:
    spool = inventory.get_spool(conn, spool_id)
    if spool is None:
        raise HTTPException(404, "spool not found")
    return spool


@router.get("/health")
def health() -> dict:
    return {"ok": True, "version": "0.1.0"}


@router.get("/slots")
def get_slots(conn=Depends(get_conn)) -> list[dict]:
    return _list_slots(conn)


@router.put("/slots/{slot_no}")
def assign_slot(slot_no: int, body: SlotAssign, conn=Depends(get_conn)) -> dict:
    try:
        return _assign_slot(conn, slot_no, body.spool_id)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/spools")
def list_spools(
    material: str = Query(""),
    brand: str = Query(""),
    low: int = Query(0),
    archived: int = Query(0),
    q: str = Query(""),
    conn=Depends(get_conn),
) -> list[dict]:
    return inventory.list_spools(
        conn,
        material=material or None,
        brand=brand or None,
        low=bool(low),
        archived=bool(archived),
        q=q or None,
    )


@router.post("/spools", status_code=201)
def create_spool(body: SpoolCreate, conn=Depends(get_conn)) -> dict:
    data = body.model_dump(exclude_unset=True)
    preset_id = data.pop("preset_id", None)
    if preset_id is None:
        raise HTTPException(400, "preset_id is required")

    if "remaining_g" not in data and "weight_g" in data:
        data["remaining_g"] = data.pop("weight_g")
    else:
        data.pop("weight_g", None)

    if "notes" not in data and data.get("label"):
        data["notes"] = data.pop("label")
    else:
        data.pop("label", None)

    for key in ("material", "brand", "diameter_mm"):
        data.pop(key, None)

    kwargs = {key: value for key, value in data.items() if key in _CREATE_SPOOL_KEYS}
    if kwargs.get("colour_hex") == "":
        kwargs["colour_hex"] = None

    try:
        return inventory.create_spool(conn, preset_id, **kwargs)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/spools/by-tag/{serial}")
def get_spool_by_tag(serial: str, conn=Depends(get_conn)) -> dict:
    if not serial.isdigit():
        raise HTTPException(404, "spool not found")
    return _spool_or_404(conn, int(serial))


@router.get("/spools/{spool_id}")
def get_spool(spool_id: int, conn=Depends(get_conn)) -> dict:
    return _spool_or_404(conn, spool_id)


@router.patch("/spools/{spool_id}")
def patch_spool(spool_id: int, body: SpoolPatch, conn=Depends(get_conn)) -> dict:
    _spool_or_404(conn, spool_id)

    data = body.model_dump(exclude_unset=True)
    archived = data.pop("archived", None)

    if "colour_name" not in data and data.get("label"):
        data["colour_name"] = data.pop("label")
    else:
        data.pop("label", None)

    for key in ("material", "brand", "diameter_mm", "weight_g"):
        data.pop(key, None)

    fields = {key: value for key, value in data.items() if key in _UPDATE_SPOOL_KEYS}

    try:
        spool = inventory.update_spool(conn, spool_id, fields) if fields else _spool_or_404(conn, spool_id)
        if archived == 1:
            spool = inventory.archive_spool(conn, spool_id)
        return spool
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.delete("/spools/{spool_id}")
def delete_spool(spool_id: int, conn=Depends(get_conn)) -> dict:
    _spool_or_404(conn, spool_id)
    try:
        return inventory.archive_spool(conn, spool_id)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/presets")
def list_presets(conn=Depends(get_conn)) -> list[dict]:
    return inventory.list_presets(conn)


@router.post("/presets", status_code=201)
def create_preset(data: dict, conn=Depends(get_conn)) -> dict:
    try:
        return inventory.create_preset(conn, data)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/presets/export")
def export_presets(conn=Depends(get_conn)) -> list[dict]:
    return [
        {key: value for key, value in preset.items() if key != "id"}
        for preset in inventory.list_presets(conn)
    ]


@router.post("/presets/import")
def import_presets(items: list[dict], conn=Depends(get_conn)) -> dict:
    imported = 0
    for item in items:
        data = {key: value for key, value in item.items() if key != "id"}
        try:
            inventory.create_preset(conn, data)
            imported += 1
        except ValueError:
            continue
    return {"imported": imported}


def _slots_table(conn, create: bool = False) -> str | None:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name LIKE '%slot%' ORDER BY name"
    ).fetchall()
    names = [row[0] for row in rows]
    if "slots" in names:
        return "slots"
    for name in names:
        if "slot" in name:
            return name

    if create:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS slots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                printer_id INTEGER NOT NULL DEFAULT 1,
                slot_no INTEGER NOT NULL,
                spool_id INTEGER,
                tag_seen TEXT,
                present INTEGER NOT NULL DEFAULT 0,
                material_code TEXT,
                colour_hex TEXT,
                updated_at TEXT,
                UNIQUE(printer_id, slot_no)
            )
            """
        )
        conn.commit()
        return "slots"

    return None


def _slots_columns(conn, table: str) -> list[str]:
    rows = conn.execute(f'PRAGMA table_info("{table}")').fetchall()
    return [row[1] for row in rows]


def _first_col(cols: list[str], *names: str) -> str | None:
    for name in names:
        if name in cols:
            return name
    return None


def _slot_meta(conn, table: str) -> dict:
    cols = _slots_columns(conn, table)
    return {
        "cols": cols,
        "slot": _first_col(cols, "slot_no", "slot", "slot_number", "no"),
        "spool": _first_col(cols, "spool_id", "spool"),
        "present": _first_col(cols, "present", "is_present"),
        "material": _first_col(cols, "material_code", "material"),
        "colour": _first_col(cols, "colour_hex", "color_hex", "colour", "color"),
        "tag": _first_col(cols, "tag_seen", "tag_key", "tag"),
        "updated": _first_col(cols, "updated_at", "updated", "ts"),
        "printer": _first_col(cols, "printer_id", "printer"),
    }


def _empty_slot(slot_no: int) -> dict:
    return {
        "slot_no": slot_no,
        "label": box.slot_label(slot_no),
        "present": False,
        "material_code": "",
        "colour_hex": "",
        "spool": None,
        "needs_match": False,
    }


def _slot_dict(conn, row, meta: dict) -> dict:
    slot_no = 0
    if meta["slot"] is not None:
        value = row[meta["slot"]]
        if value is not None:
            slot_no = int(value)

    spool_id = None
    if meta["spool"] is not None:
        spool_id = row[meta["spool"]]

    spool = inventory.get_spool(conn, spool_id) if spool_id is not None else None

    present = spool is not None
    if meta["present"] is not None:
        value = row[meta["present"]]
        if value is not None:
            present = bool(value)

    material_code = ""
    if meta["material"] is not None:
        material_code = row[meta["material"]] or ""

    colour_hex = ""
    if meta["colour"] is not None:
        colour_hex = row[meta["colour"]] or ""
    if not colour_hex and spool is not None:
        colour_hex = spool.get("colour_hex", "")

    return {
        "slot_no": slot_no,
        "label": box.slot_label(slot_no),
        "present": present,
        "material_code": material_code,
        "colour_hex": colour_hex,
        "spool": spool,
        "needs_match": bool(present and spool is None),
    }


def _slot_where(meta: dict, slot_no: int, params: list) -> str:
    clauses = []
    if meta["printer"] is not None:
        clauses.append(f'"{meta["printer"]}" = ?')
        params.append(1)
    if meta["slot"] is not None:
        clauses.append(f'"{meta["slot"]}" = ?')
        params.append(slot_no)
    return " AND ".join(clauses)


def _list_slots(conn) -> list[dict]:
    table = _slots_table(conn)
    found: dict[int, dict] = {}

    if table is not None:
        meta = _slot_meta(conn, table)
        if meta["slot"] is not None:
            params: list = []
            where = ""
            if meta["printer"] is not None:
                where = f' WHERE "{meta["printer"]}" = ?'
                params.append(1)

            rows = conn.execute(
                f'SELECT * FROM "{table}"{where} ORDER BY "{meta["slot"]}"',
                params,
            ).fetchall()

            for row in rows:
                slot = _slot_dict(conn, row, meta)
                found.setdefault(slot["slot_no"], slot)

    ordered = [found[number] for number in sorted(found) if number != 0]
    ordered.append(found.get(0, _empty_slot(0)))
    return ordered


def _get_slot(conn, slot_no: int) -> dict:
    if slot_no == 0:
        return _empty_slot(0)

    table = _slots_table(conn)
    if table is None:
        return _empty_slot(slot_no)

    meta = _slot_meta(conn, table)
    if meta["slot"] is None:
        return _empty_slot(slot_no)

    params: list = []
    where = _slot_where(meta, slot_no, params)
    if not where:
        return _empty_slot(slot_no)

    row = conn.execute(f'SELECT * FROM "{table}" WHERE {where}', params).fetchone()
    if row is None:
        return _empty_slot(slot_no)

    return _slot_dict(conn, row, meta)


def _assign_slot(conn, slot_no: int, spool_id: int | None) -> dict:
    if spool_id is not None and inventory.get_spool(conn, spool_id) is None:
        raise ValueError("spool not found")

    table = _slots_table(conn, create=True)
    meta = _slot_meta(conn, table)
    if meta["slot"] is None:
        raise ValueError("slot table has no slot column")

    now = datetime.now().isoformat(timespec="seconds")

    update_cols = []
    update_params: list = []
    if meta["spool"] is not None:
        update_cols.append(f'"{meta["spool"]}" = ?')
        update_params.append(spool_id)
    if meta["present"] is not None:
        update_cols.append(f'"{meta["present"]}" = ?')
        update_params.append(1 if spool_id is not None else 0)
    if meta["material"] is not None:
        update_cols.append(f'"{meta["material"]}" = ?')
        update_params.append("")
    if meta["colour"] is not None:
        update_cols.append(f'"{meta["colour"]}" = ?')
        update_params.append("")
    if meta["tag"] is not None:
        update_cols.append(f'"{meta["tag"]}" = ?')
        update_params.append("")
    if meta["updated"] is not None:
        update_cols.append(f'"{meta["updated"]}" = ?')
        update_params.append(now)

    where_params: list = []
    where = _slot_where(meta, slot_no, where_params)

    with conn:
        if update_cols and where:
            cursor = conn.execute(
                f'UPDATE "{table}" SET {", ".join(update_cols)} WHERE {where}',
                [*update_params, *where_params],
            )
            if cursor.rowcount == 0:
                insert_cols = [meta["slot"]]
                insert_params = [slot_no]

                if meta["printer"] is not None:
                    insert_cols.append(meta["printer"])
                    insert_params.append(1)
                if meta["spool"] is not None:
                    insert_cols.append(meta["spool"])
                    insert_params.append(spool_id)
                if meta["present"] is not None:
                    insert_cols.append(meta["present"])
                    insert_params.append(1 if spool_id is not None else 0)
                if meta["material"] is not None:
                    insert_cols.append(meta["material"])
                    insert_params.append("")
                if meta["colour"] is not None:
                    insert_cols.append(meta["colour"])
                    insert_params.append("")
                if meta["tag"] is not None:
                    insert_cols.append(meta["tag"])
                    insert_params.append("")
                if meta["updated"] is not None:
                    insert_cols.append(meta["updated"])
                    insert_params.append(now)

                placeholders = ", ".join("?" for _ in insert_cols)
                quoted_cols = ", ".join(f'"{col}"' for col in insert_cols)
                try:
                    conn.execute(
                        f'INSERT INTO "{table}" ({quoted_cols}) VALUES ({placeholders})',
                        insert_params,
                    )
                except sqlite3.IntegrityError:
                    if update_cols:
                        conn.execute(
                            f'UPDATE "{table}" SET {", ".join(update_cols)} WHERE {where}',
                            [*update_params, *where_params],
                        )

        if spool_id is not None and meta["spool"] is not None:
            clear_params: list = [spool_id]
            clear_where = f'"{meta["spool"]}" = ?'
            if meta["printer"] is not None:
                clear_where += f' AND "{meta["printer"]}" = ?'
                clear_params.append(1)
            if meta["slot"] is not None:
                clear_where += f' AND "{meta["slot"]}" != ?'
                clear_params.append(slot_no)

            clear_cols = []
            clear_values: list = []
            if meta["spool"] is not None:
                clear_cols.append(f'"{meta["spool"]}" = ?')
                clear_values.append(None)
            if meta["present"] is not None:
                clear_cols.append(f'"{meta["present"]}" = ?')
                clear_values.append(0)
            if meta["updated"] is not None:
                clear_cols.append(f'"{meta["updated"]}" = ?')
                clear_values.append(now)

            if clear_cols:
                conn.execute(
                    f'UPDATE "{table}" SET {", ".join(clear_cols)} WHERE {clear_where}',
                    [*clear_values, *clear_params],
                )

    return _get_slot(conn, slot_no)


def _list_prints(conn, limit: int = 50) -> list[dict]:
    fn = getattr(usage, "list_prints", None)
    if fn is not None:
        return fn(conn, limit=limit)

    rows = conn.execute(
        """
        SELECT id, filename, started_at, ended_at, state, progress, estimated, usage_known
        FROM prints
        ORDER BY id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()

    result = []
    for row in rows:
        usage_rows = conn.execute(
            "SELECT spool_id, slot_no, grams, source FROM usage WHERE print_id = ? ORDER BY id",
            (row["id"],),
        ).fetchall()

        usage_list = []
        for u in usage_rows:
            spool = inventory.get_spool(conn, u["spool_id"]) if u["spool_id"] is not None else None
            usage_list.append(
                {
                    "spool_id": u["spool_id"],
                    "label": spool["label"] if spool else "",
                    "slot_no": u["slot_no"],
                    "grams": u["grams"],
                    "source": u["source"],
                }
            )

        result.append(
            {
                "id": row["id"],
                "filename": row["filename"],
                "started_at": row["started_at"],
                "ended_at": row["ended_at"],
                "state": row["state"],
                "progress": row["progress"],
                "estimated": row["estimated"],
                "usage_known": row["usage_known"],
                "usage": usage_list,
            }
        )

    return result


def _tag_payload(conn, spool_id: int, uid: str | None = None) -> dict:
    spool = inventory.get_spool(conn, spool_id)
    if spool is None:
        raise HTTPException(404, "spool not found")

    if uid is not None:
        inventory.update_spool(conn, spool_id, {"tag_uid": uid})
        spool = inventory.get_spool(conn, spool_id)

    preset = inventory.get_preset(conn, spool["preset_id"])
    if preset is None:
        raise HTTPException(400, "preset not found")

    plain = tagcodec.payload_for_spool(spool, preset, date.today())
    encrypted = tagcodec.encrypt_payload(plain)

    blocks = {
        "4": encrypted[0:16].hex(),
        "5": encrypted[16:32].hex(),
        "6": encrypted[32:48].hex(),
    }

    key_a_hex = None
    if uid is not None:
        try:
            key_a_hex = tagcodec.derive_key_a(bytes.fromhex(uid)).hex()
        except ValueError as e:
            raise HTTPException(400, str(e))

    return {
        "spool_id": spool_id,
        "plain": plain,
        "encrypted_hex": encrypted.hex(),
        "blocks": blocks,
        "key_a_hex": key_a_hex,
    }


_SETTINGS_SECTIONS = ("printer", "camera", "spools", "api")
_SETTINGS_ALLOWED = {
    "printer": {"adapter", "host", "port", "poll_seconds"},
    "camera": {"go2rtc_url"},
    "spools": {"low_threshold_g"},
    "api": {"token"},
}


@router.post("/spools/{spool_id}/weigh")
def weigh_spool(spool_id: int, body: WeighBody, conn=Depends(get_conn)) -> dict:
    _spool_or_404(conn, spool_id)

    weigh = getattr(inventory, "weigh_spool", None)
    if weigh is None:
        weigh = inventory.weigh_in

    try:
        return weigh(conn, spool_id, body.gross_g)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/spools/{spool_id}/usage")
def spool_usage(spool_id: int, conn=Depends(get_conn)) -> list[dict]:
    _spool_or_404(conn, spool_id)

    fn = getattr(usage, "spool_usage", None)
    if fn is None:
        fn = inventory.spool_usage

    return fn(conn, spool_id)


@router.post("/spools/{spool_id}/tag-payload")
def tag_payload(spool_id: int, body: TagBody, conn=Depends(get_conn)) -> dict:
    return _tag_payload(conn, spool_id, body.uid)


@router.get("/prints")
def list_prints(limit: int = Query(50), conn=Depends(get_conn)) -> list[dict]:
    return _list_prints(conn, limit)


@router.post("/check")
def check(body: CheckBody, conn=Depends(get_conn)) -> dict:
    entries = []

    for index, grams in enumerate(body.grams):
        if grams <= 0:
            continue

        slot_no = usage.filament_to_slot(index, len(body.grams))
        slot = _get_slot(conn, slot_no)
        spool = slot.get("spool")

        if spool is None:
            remaining = 0.0
            spool_label = "Empty slot"
            enough = False
        else:
            remaining = spool["remaining_g"]
            spool_label = spool["label"]
            enough = remaining >= grams

        entries.append(
            {
                "slot_no": slot_no,
                "label": slot.get("label", box.slot_label(slot_no)),
                "needed_g": grams,
                "remaining_g": remaining,
                "enough": enough,
                "spool_label": spool_label,
            }
        )

    return {"ok": all(entry["enough"] for entry in entries), "slots": entries}


@router.get("/printer")
def printer(request: Request) -> dict:
    watcher = request.app.state.watcher
    adapter = request.app.state.adapter
    engine = request.app.state.engine
    info = adapter.info()
    snap = getattr(watcher, "last_snapshot", None)

    if snap is None:
        connected = False
        state = "offline"
        filename = ""
        progress = 0.0
    else:
        connected = snap.connected
        state = snap.state
        filename = snap.filename
        progress = snap.progress

    camera = request.app.state.cfg.get("camera", {})

    return {
        "adapter": info.get("adapter", adapter.name),
        "host": info.get("host", ""),
        "port": info.get("port", 0),
        "connected": connected,
        "state": state,
        "filename": filename,
        "progress": progress,
        "camera_url": camera.get("go2rtc_url", ""),
        "current": engine.status(),
    }


@router.get("/settings")
def get_settings(request: Request) -> dict:
    cfg = request.app.state.cfg
    return {section: cfg.get(section, {}) for section in _SETTINGS_SECTIONS}


@router.put("/settings")
def put_settings(body: dict, request: Request) -> dict:
    updates = {}

    for section in _SETTINGS_SECTIONS:
        if section not in body or not isinstance(body[section], dict):
            continue

        updates[section] = {
            key: value
            for key, value in body[section].items()
            if key in _SETTINGS_ALLOWED[section]
        }

    cfg = config.deep_merge(request.app.state.cfg, updates)
    config.save_config(request.app.state.config_path, cfg)
    request.app.state.cfg = cfg

    return {"saved": True, "restart_required": True}
