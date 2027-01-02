from __future__ import annotations

import sqlite3
import re
import asyncio
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict
from typing import Optional

import spoolsync.box as box
import spoolsync.config as config
import spoolsync.control as control
import spoolsync.db as db
import spoolsync.inventory as inventory
import spoolsync.moisture as moisture
import spoolsync.qr as qr
import spoolsync.storage as storage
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
    empty_spool_g: Optional[float] = None
    filament_only: bool = False


class TagBody(BaseModel):
    uid: Optional[str] = None
    link: bool = True  # False = don't save uid on the spool yet (app links after a verified write)


class TagInspectBody(BaseModel):
    uid: str
    blocks: dict[str, str]


class PresetCodesPatch(BaseModel):
    cfs_material_code: Optional[str] = None
    cfs_vendor_code: Optional[str] = None
    cfs_verified: Optional[bool] = None
    moisture_rate: Optional[float] = None


class CheckBody(BaseModel):
    grams: list[float]
    types: list[str] = []
    colours: list[str] = []
    names: list[str] = []


class SlotAssign(BaseModel):
    spool_id: Optional[int] = None


class StorageGroupCreate(BaseModel):
    name: str
    slots: int = 0
    protection: str = "exposed"
    slotless: bool = False
    print_from: bool = False
    materials: Optional[str] = None
    required_for: Optional[str] = None


class StorageGroupPatch(BaseModel):
    name: Optional[str] = None
    protection: Optional[str] = None
    print_from: Optional[bool] = None
    materials: Optional[str] = None
    required_for: Optional[str] = None


class StorageSlotCreate(BaseModel):
    name: str
    protection: str = "exposed"
    print_from: bool = False
    materials: Optional[str] = None
    required_for: Optional[str] = None


class StorageSlotPatch(BaseModel):
    name: Optional[str] = None
    protection: Optional[str] = None
    print_from: Optional[bool] = None
    materials: Optional[str] = None
    required_for: Optional[str] = None


class MoveBody(BaseModel):
    slot_id: Optional[int] = None
    group_id: Optional[int] = None
    cfs_slot: Optional[int] = None  # 1-16: into that CFS slot


class LoadBody(BaseModel):
    target_slot_id: Optional[int] = None
    displaced: Optional[dict] = None
    loaded_on_printer: bool = False   # it's already on the printer - mark it feeding now


class UnloadBody(BaseModel):
    slot_id: Optional[int] = None


class HomeBody(BaseModel):
    axes: str


class JogBody(BaseModel):
    axis: str
    distance: float


class TempBody(BaseModel):
    heater: str
    target: float


class LightBody(BaseModel):
    on: bool


class MacroBody(BaseModel):
    name: str


_CREATE_SPOOL_KEYS = {
    "finish",
    "colour_style",
    "colour_hexes",
    "colour_hex",
    "colour_name",
    "remaining_g",
    "location",
    "notes",
    "low_threshold_g",
    "tag_uid",
}

_UPDATE_SPOOL_KEYS = {
    "colour_style",
    "colour_hexes",
    "finish",
    "preset_id",
    "colour_hex",
    "colour_name",
    "location",
    "notes",
    "low_threshold_g",
    "tag_uid",
}


def _spool_with_place(conn, spool: dict | None) -> dict | None:
    if spool is None:
        return None

    enriched = dict(spool)
    enriched["place"] = storage.place_of(conn, spool["id"])
    moisture_value = round(moisture.current(conn, enriched), 2)
    enriched["moisture"] = moisture_value
    enriched["moisture_status"] = moisture.status(moisture_value)
    # in a dryer: about how long until it's dry
    if (enriched["place"] or {}).get("protection") == "drying" and moisture_value > 0:
        hours = moisture_value * moisture.dry_hours_for(inventory.get_preset(conn, spool["preset_id"]))
        enriched["dry_in_h"] = round(hours, 1)
    return enriched


def _spool_or_404(conn, spool_id: int) -> dict:
    spool = inventory.get_spool(conn, spool_id)
    if spool is None:
        raise HTTPException(404, "spool not found")
    return _spool_with_place(conn, spool)


def _storage_http_error(exc: ValueError) -> HTTPException:
    message = str(exc)
    if message in {"group not found", "slot not found", "unknown slot", "spool not found"}:
        return HTTPException(404, message)
    return HTTPException(400, message)


@router.get("/health")
def health() -> dict:
    return {"ok": True, "version": "0.1.0"}


@router.get("/slots")
def get_slots(conn=Depends(get_conn), request: Request = None) -> list[dict]:
    slots = _list_slots(conn)
    # the slot feeding the nozzle and whether it's loading / unloading, as the K2 reports it
    # (the feed poll reads it every 2 s; else the cached link state)
    current, phase = None, None
    feed = getattr(request.app.state, "feed", None) if request is not None else None
    link = getattr(request.app.state, "creality", None) if request is not None else None
    if feed is not None and getattr(feed, "_toolhead_key", None) is not None:
        th = feed.toolhead()
        current, phase = th["slot"], th["state"]
    elif link is not None:
        from spoolsync.creality_link import selected_slot
        try:
            current = selected_slot(link.state(max_age=15))
        except Exception:
            current = None
        phase = "loaded" if current is not None else None
    # the running print's use so far, live (charged to the spool when the print ends)
    engine = getattr(request.app.state, "engine", None) if request is not None else None
    live = engine.live_usage() if engine is not None and hasattr(engine, "live_usage") else {}
    for s in slots:
        sp = s.get("spool")
        if sp and live.get(sp.get("id")):
            used = live[sp["id"]]
            sp["used_this_print_g"] = used
            sp["remaining_g"] = round(max(0.0, (sp.get("remaining_g") or 0.0) - used), 1)
            if sp.get("full_g"):
                sp["percent"] = min(100, round(100 * sp["remaining_g"] / sp["full_g"]))
    for s in slots:
        mine = current is not None and int(s.get("slot_no", -1)) == current
        s["in_toolhead"] = mine and phase == "loaded"
        s["toolhead_state"] = phase if mine else None
    return slots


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
    return [
        _spool_with_place(conn, spool)
        for spool in inventory.list_spools(
            conn,
            material=material or None,
            brand=brand or None,
            low=bool(low),
            archived=bool(archived),
            q=q or None,
        )
    ]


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
        return _spool_with_place(conn, inventory.create_spool(conn, preset_id, **kwargs))
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/spools/by-tag/{serial}")
def get_spool_by_tag(serial: str, conn=Depends(get_conn)) -> dict:
    if not serial.isdigit():
        raise HTTPException(404, "spool not found")
    return _spool_or_404(conn, int(serial))


@router.get("/spools/by-uid/{uid}")
def get_spool_by_uid(uid: str, conn=Depends(get_conn)) -> dict:
    spool = inventory.get_spool_by_uid(conn, uid)
    if spool is None:
        raise HTTPException(404, "spool not found")
    return _spool_with_place(conn, spool)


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
        elif archived == 0:
            spool = inventory.unarchive_spool(conn, spool_id)
        return _spool_with_place(conn, spool)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.delete("/spools/{spool_id}")
def delete_spool(spool_id: int, permanent: int = Query(0), conn=Depends(get_conn)):
    """Archive a spool, or with ?permanent=1 delete it and its usage history for good."""
    _spool_or_404(conn, spool_id)
    if permanent:
        inventory.delete_spool(conn, spool_id)
        return {"deleted": spool_id}
    try:
        return _spool_with_place(conn, inventory.archive_spool(conn, spool_id))
    except ValueError as e:
        raise HTTPException(400, str(e))


class BulkBody(BaseModel):
    ids: list[int]
    action: str  # "move" | "archive" | "delete"
    slot_id: Optional[int] = None
    group_id: Optional[int] = None
    cfs_slot: Optional[int] = None


@router.post("/spools/bulk")
def bulk_spools(body: BulkBody, conn=Depends(get_conn)) -> dict:
    """Move, archive or delete (for good) several spools at once. Move is all-or-nothing;
    archive/delete report per spool what couldn't be done."""
    ids = list(dict.fromkeys(body.ids))
    if not ids:
        raise HTTPException(400, "no spools chosen")
    if body.action == "move":
        try:
            moved = storage.bulk_move(conn, ids, body.slot_id, group_id=body.group_id, cfs_slot=body.cfs_slot)
        except ValueError as e:
            raise _storage_http_error(e)
        return {"done": moved, "errors": {}}
    if body.action not in ("archive", "delete"):
        raise HTTPException(400, "unknown action")
    done, errors = [], {}
    for sid in ids:
        if inventory.get_spool(conn, sid) is None:
            errors[str(sid)] = "spool not found"
            continue
        try:
            if body.action == "delete":
                inventory.delete_spool(conn, sid)
            else:
                inventory.archive_spool(conn, sid)
            done.append(sid)
        except ValueError as e:
            errors[str(sid)] = str(e)
    return {"done": done, "errors": errors}


@router.post("/spools/{spool_id}/clone", status_code=201)
def clone_spool(spool_id: int, body: MoveBody | None = None, conn=Depends(get_conn)) -> dict:
    """A new full spool like this one; optionally put straight into a storage place."""
    _spool_or_404(conn, spool_id)
    new = inventory.clone_spool(conn, spool_id)
    if body is not None and (body.slot_id is not None or body.group_id is not None
                             or getattr(body, "cfs_slot", None) is not None):
        try:
            storage.move_spool(conn, new["id"], body.slot_id, group_id=body.group_id,
                               cfs_slot=getattr(body, "cfs_slot", None))
        except ValueError as e:
            raise _storage_http_error(e)
    return _spool_or_404(conn, new["id"])


@router.get("/presets")
def list_presets(conn=Depends(get_conn)) -> list[dict]:
    presets = inventory.list_presets(conn)
    counts = dict(conn.execute("SELECT preset_id, COUNT(*) FROM spools GROUP BY preset_id").fetchall())
    for preset in presets:
        preset["spool_count"] = counts.get(preset["id"], 0)
        # what blank moisture / drying boxes mean for this material
        preset["moisture_rate_default"] = round(moisture.rate_for({"material": preset["material"]}), 4)
        preset["dry_hours_default"] = moisture.dry_hours_for({"material": preset["material"]})
    return presets


@router.post("/presets", status_code=201)
def create_preset(data: dict, conn=Depends(get_conn)) -> dict:
    try:
        return inventory.create_preset(conn, data)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.patch("/presets/{preset_id}")
def patch_preset(preset_id: int, fields: dict, conn=Depends(get_conn)) -> dict:
    fields = {k: v for k, v in fields.items() if k not in ("id", "spool_count")}
    try:
        return inventory.update_preset(conn, preset_id, fields)
    except ValueError as e:
        message = str(e)
        if message == "unknown preset":
            raise HTTPException(404, "preset not found")
        raise HTTPException(400, message)


class ColourTemp(BaseModel):
    colour_hex: str
    colour_name: str = ""
    nozzle_temp: Optional[float] = None
    bed_temp: Optional[float] = None
    orca: Optional[dict] = None


@router.get("/presets/{preset_id}/colour-temps")
def get_colour_temps(preset_id: int, conn=Depends(get_conn)) -> list[dict]:
    """Colours of this preset (from its spools, plus any with their own temps)."""
    if inventory.get_preset(conn, preset_id) is None:
        raise HTTPException(404, "preset not found")
    return inventory.colour_temps(conn, preset_id)


@router.put("/presets/{preset_id}/colour-temps")
def put_colour_temps(preset_id: int, body: list[ColourTemp], conn=Depends(get_conn)) -> list[dict]:
    """Replace the per-colour settings: temps + Orca settings (anything left out = the preset's)."""
    try:
        return inventory.set_colour_temps(conn, preset_id, [e.model_dump() for e in body])
    except ValueError as e:
        if str(e) == "unknown preset":
            raise HTTPException(404, "preset not found")
        raise HTTPException(400, "bad value: " + str(e) if str(e).startswith("orca.") else str(e))


@router.get("/presets/{preset_id}/overrides")
def preset_overrides(preset_id: int, conn=Depends(get_conn)) -> list[dict]:
    """Spools of this preset that keep their own value instead of the preset's (today only
    the empty-spool weight, set by weighing)."""
    if inventory.get_preset(conn, preset_id) is None:
        raise HTTPException(404, "preset not found")
    rows = conn.execute(
        "SELECT id FROM spools WHERE preset_id = ? AND empty_spool_g IS NOT NULL ORDER BY archived, id",
        (preset_id,),
    ).fetchall()
    out = []
    for row in rows:
        s = inventory.get_spool(conn, row["id"])
        out.append({"id": s["id"], "colour_name": s["colour_name"], "colour_hex": s["colour_hex"],
                    "archived": bool(s["archived"]), "empty_spool_g": s["empty_spool_g"]})
    return out


class ResetOverridesBody(BaseModel):
    ids: list[int]


@router.post("/presets/{preset_id}/reset-overrides")
def reset_preset_overrides(preset_id: int, body: ResetOverridesBody, conn=Depends(get_conn)) -> dict:
    """Make the given spools follow the preset's empty-spool weight again."""
    if inventory.get_preset(conn, preset_id) is None:
        raise HTTPException(404, "preset not found")
    ids = list(dict.fromkeys(body.ids))
    with conn:
        for sid in ids:
            conn.execute("UPDATE spools SET empty_spool_g = NULL WHERE id = ? AND preset_id = ?", (sid, preset_id))
    return {"reset": ids}


def patch_preset_codes(preset_id: int, body: PresetCodesPatch, conn) -> dict:
    return patch_preset(preset_id, body.model_dump(exclude_unset=True), conn)


@router.delete("/presets/{preset_id}", status_code=204)
def delete_preset(preset_id: int, conn=Depends(get_conn)):
    try:
        inventory.delete_preset(conn, preset_id)
    except ValueError as e:
        if str(e) == "unknown preset":
            raise HTTPException(404, "preset not found")
        n = inventory.preset_spool_count(conn, preset_id)
        raise HTTPException(409, f"{n} spool(s) use this preset - change or delete them first")


@router.get("/presets/export")
def export_presets(conn=Depends(get_conn)) -> list[dict]:
    return [
        {key: value for key, value in preset.items() if key != "id"}
        for preset in inventory.list_presets(conn)
    ]


@router.post("/presets/import")
def import_presets(items: list[dict], conn=Depends(get_conn)) -> dict:
    """Import an exported list. A preset with the same brand + material + name as one that
    exists updates it (its spools keep pointing at it); anything else is added."""
    def key(p):
        return tuple(" ".join(str(p.get(k) or "").split()).lower() for k in ("brand", "material", "name"))

    # if a name exists twice (e.g. leftover duplicates), update the one with spools, else the oldest
    existing = {}
    for p in sorted(inventory.list_presets(conn), key=lambda p: (-inventory.preset_spool_count(conn, p["id"]), p["id"])):
        existing.setdefault(key(p), p["id"])
    imported = updated = 0
    skipped = []
    for item in items:
        data = {k: v for k, v in item.items() if k not in ("id", "cfs", "spool_count")}
        try:
            if key(data) in existing:
                inventory.update_preset(conn, existing[key(data)], data)
                updated += 1
            else:
                new = inventory.create_preset(conn, data)
                existing[key(data)] = new["id"]
                imported += 1
        except ValueError as e:
            skipped.append(f"{data.get('name', '?')}: {e}")
    return {"imported": imported, "updated": updated, "skipped": skipped}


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


def _slot_dict(conn, row) -> dict:
    slot_no = int(row["slot_no"] or 0)
    spool_id = row["spool_id"]
    spool = _spool_with_place(conn, inventory.get_spool(conn, spool_id)) if spool_id is not None else None

    present = spool is not None
    if row["present"] is not None:
        present = bool(row["present"])

    material_code = row["material_code"] or ""
    colour_hex = row["colour_hex"] or ""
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
        "suggestions": _slot_suggestions(conn, material_code, colour_hex) if present and spool is None else [],
    }


def _rgb(hex_value: str):
    h = (hex_value or "").strip().lstrip("#")[:6]
    try:
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) if len(h) == 6 else None
    except ValueError:
        return None


def _slot_suggestions(conn, material_code: str, colour_hex: str, limit: int = 6) -> list[int]:
    """Spools most likely to be in an unknown CFS slot: same material code as the printer
    reports, then nearest colour. Spools already in another CFS slot come last."""
    from spoolsync.cfs_codes import effective

    want = _rgb(colour_hex)
    in_cfs = {r[0] for r in conn.execute(
        "SELECT spool_id FROM slots WHERE printer_id = 1 AND slot_no BETWEEN 1 AND 16 AND spool_id IS NOT NULL")}
    ranked = []
    for sp in inventory.list_spools(conn):
        preset = inventory.get_preset(conn, sp["preset_id"]) or {}
        same_material = bool(material_code) and effective(preset, sp.get("finish") or "")["material_code"] == material_code
        rgb = _rgb(sp.get("colour_hex") or "")
        dist = sum((a - b) ** 2 for a, b in zip(rgb, want)) ** 0.5 if rgb and want else 999
        if not same_material and dist > 60:
            continue
        ranked.append((sp["id"] in in_cfs, not same_material, dist, sp["id"]))
    ranked.sort()
    return [r[3] for r in ranked[:limit]]


def _list_slots(conn) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM slots WHERE printer_id = 1 ORDER BY slot_no"
    ).fetchall()
    found: dict[int, dict] = {}

    for row in rows:
        slot = _slot_dict(conn, row)
        found.setdefault(slot["slot_no"], slot)

    ordered = [found[number] for number in sorted(found) if number != 0]
    ordered.append(found.get(0, _empty_slot(0)))
    return ordered


def _get_slot(conn, slot_no: int) -> dict:
    row = conn.execute(
        "SELECT * FROM slots WHERE printer_id = 1 AND slot_no = ?",
        (slot_no,),
    ).fetchone()
    if row is None:
        return _empty_slot(slot_no)

    return _slot_dict(conn, row)


def _assign_slot(conn, slot_no: int, spool_id: int | None) -> dict:
    """Say which spool is in a slot. A CFS slot is a place like a storage slot: the spool leaves
    wherever else it was and the one it replaces swaps into that place (storage.set_cfs_spool).
    Slot 0 (the side holder) is only which spool is feeding."""
    if 1 <= slot_no <= 16:
        storage.set_cfs_spool(conn, slot_no, spool_id)
        return _get_slot(conn, slot_no)
    if spool_id is not None and inventory.get_spool(conn, spool_id) is None:
        raise ValueError("spool not found")

    now = datetime.now().isoformat(timespec="seconds")
    row = conn.execute(
        "SELECT * FROM slots WHERE printer_id = 1 AND slot_no = ?",
        (slot_no,),
    ).fetchone()
    with conn:
        if row is None:
            conn.execute(
                "INSERT INTO slots (printer_id, slot_no, spool_id, present, material_code, colour_hex,"
                " tag_seen, updated_at) VALUES (1, ?, ?, ?, '', '', '', ?)",
                (slot_no, spool_id, 1 if spool_id is not None else 0, now),
            )
        else:
            conn.execute(
                "UPDATE slots SET spool_id = ?, present = ?, material_code = '', colour_hex = '',"
                " tag_seen = '', updated_at = ? WHERE printer_id = 1 AND slot_no = ?",
                (spool_id, 1 if spool_id is not None else 0, now, slot_no),
            )
        if spool_id is not None:  # on the side holder now, so not in the CFS
            conn.execute(
                "UPDATE slots SET spool_id = NULL, present = CASE WHEN tag_seen != '' THEN present ELSE 0 END,"
                " updated_at = ? WHERE printer_id = 1 AND spool_id = ? AND slot_no != ?",
                (now, spool_id, slot_no),
            )

    return _get_slot(conn, slot_no)


def _measured(box_meta) -> dict:
    """What the K2 measured for a print (Klipper filament_used, all colours) next to what
    SpoolSync charged and the purge estimate in that. Grams from mm assume 1.75 mm PLA."""
    import json as _json
    import math

    try:
        meta = _json.loads(box_meta or "{}") or {}
    except ValueError:
        return {}
    out = {}
    if meta.get("printer_used_mm"):
        out["printer_used_g"] = round(meta["printer_used_mm"] * math.pi * 0.875 ** 2 / 1000 * 1.24, 1)
    if meta.get("charged_g") is not None:
        out["charged_g"] = meta["charged_g"]
    if meta.get("purge_g"):
        out["purge_g"] = meta["purge_g"]
    return out


def _list_prints(conn, limit: int = 50) -> list[dict]:
    fn = getattr(usage, "list_prints", None)
    if fn is not None:
        return fn(conn, limit=limit)

    rows = conn.execute(
        """
        SELECT id, filename, started_at, ended_at, state, progress, estimated, usage_known, box_meta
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
                **_measured(row["box_meta"]),
            }
        )

    return result


def _parse_uid(uid: str) -> bytes:
    try:
        uid_bytes = bytes.fromhex(uid)
    except ValueError:
        raise HTTPException(400, "invalid uid")
    if len(uid_bytes) not in (4, 7, 10):
        raise HTTPException(400, "invalid uid")
    return uid_bytes


def _tag_payload(conn, spool_id: int, uid: str | None = None, link: bool = True) -> dict:
    spool = inventory.get_spool(conn, spool_id)
    if spool is None:
        raise HTTPException(404, "spool not found")

    uid_bytes = _parse_uid(uid) if uid else None

    if uid_bytes is not None and link:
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
    key_b_hex = None
    trailer_hex = None
    if uid_bytes is not None:
        key_a_hex = tagcodec.derive_key_a(uid_bytes).hex()
        key_b_hex = key_a_hex
        trailer_hex = tagcodec.sector_trailer(uid_bytes).hex()
        blocks["7"] = trailer_hex

    return {
        "spool_id": spool_id,
        "plain": plain,
        "encrypted_hex": encrypted.hex(),
        "blocks": blocks,
        "key_a_hex": key_a_hex,
        "key_b_hex": key_b_hex,
        "trailer_hex": trailer_hex,
    }


_SETTINGS_SECTIONS = ("printer", "camera", "spools", "api", "files", "orca", "notify")
_SETTINGS_ALLOWED = {
    "notify": {"print_done", "print_failed", "print_cancelled", "paused", "spool_low", "swap_stuck", "swap_stuck_min"},
    "orca": {"mix_temps"},
    "files": {"keep_on_printer"},
    "printer": {"adapter", "host", "port", "poll_seconds"},
    "camera": {"go2rtc_url"},
    "spools": {"low_threshold_g", "currency", "default_cost_per_kg"},
    "api": {"token"},
}


@router.post("/spools/{spool_id}/weigh")
def weigh_spool(spool_id: int, body: WeighBody, conn=Depends(get_conn)) -> dict:
    _spool_or_404(conn, spool_id)

    try:
        return _spool_with_place(conn, inventory.weigh_in(conn, spool_id, body.gross_g,
                                                          body.empty_spool_g, body.filament_only))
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
    return _tag_payload(conn, spool_id, body.uid, body.link)


@router.post("/spools/{spool_id}/tag-link")
def tag_link(spool_id: int, body: TagBody, conn=Depends(get_conn)) -> dict:
    """Save the tag UID on the spool - the app calls this only after a verified write."""
    if inventory.get_spool(conn, spool_id) is None:
        raise HTTPException(404, "spool not found")
    if not body.uid:
        raise HTTPException(400, "uid required")
    _parse_uid(body.uid)
    inventory.update_spool(conn, spool_id, {"tag_uid": body.uid})
    return _spool_with_place(conn, inventory.get_spool(conn, spool_id))


@router.get("/tags/key/{uid}")
def tag_key(uid: str, conn=Depends(get_conn)) -> dict:
    uid_bytes = _parse_uid(uid)
    return {"uid": uid, "key_a_hex": tagcodec.derive_key_a(uid_bytes).hex()}


def _inspect_blocks(blocks: dict[str, str]) -> bytes:
    data = b""
    for block_no in ("4", "5", "6"):
        hex_value = blocks.get(block_no)
        if not hex_value:
            raise HTTPException(400, "invalid blocks")
        try:
            block = bytes.fromhex(hex_value)
        except ValueError:
            raise HTTPException(400, "invalid blocks")
        if len(block) != 16:
            raise HTTPException(400, "invalid blocks")
        data += block
    return data


@router.post("/tags/inspect")
def inspect_tag(body: TagInspectBody, conn=Depends(get_conn)) -> dict:
    _parse_uid(body.uid)
    data = _inspect_blocks(body.blocks)

    results = []
    for name, key in tagcodec.PAYLOAD_KEY_CANDIDATES.items():
        plain = tagcodec.decrypt_with_key(data, key)
        valid = plain is not None and tagcodec._is_upper_alnum(plain)
        fields = tagcodec.split_fields(plain) if valid else None
        results.append(
            {
                "key": name,
                "plain": plain,
                "valid": valid,
                "fields": fields,
            }
        )

    payload_key_in_use = next(
        (
            name
            for name, key in tagcodec.PAYLOAD_KEY_CANDIDATES.items()
            if key == tagcodec.PAYLOAD_KEY
        ),
        None,
    )

    return {"results": results, "payload_key_in_use": payload_key_in_use}


@router.get("/prints")
def list_prints(limit: int = Query(50), conn=Depends(get_conn), request: Request = None) -> list[dict]:
    from . import costs
    cfg = request.app.state.cfg if request is not None else {}
    return costs.add_costs(conn, cfg, _list_prints(conn, limit))


@router.get("/notifications")
async def notifications(request: Request, after: int = Query(0), boot: str = Query(""),
                        wait: int = Query(0)) -> dict:
    """Phone app feed (spoolsync/notify.py). wait > 0 long-polls up to that many seconds (max 50)
    for something new. after=-1 asks only for the current cursor."""
    import asyncio

    n = request.app.state.notifier
    if after < 0:
        return {"boot": n.boot, "last_id": n.latest_id(), "items": []}
    deadline = asyncio.get_running_loop().time() + max(0, min(int(wait), 50))
    while True:
        out = n.since(after, boot)
        if out["items"] or (boot and boot != n.boot) or asyncio.get_running_loop().time() >= deadline:
            return out
        if await request.is_disconnected():
            return out
        await asyncio.sleep(1)


@router.post("/notifications/test")
def notifications_test(request: Request) -> dict:
    item = request.app.state.notifier.add("test", "SpoolSync test", "Notifications work on this phone.", "/settings.html")
    return {"sent": True, "item": item}


@router.get("/costs/monthly")
def costs_monthly(request: Request, months: int = Query(12), conn=Depends(get_conn)) -> dict:
    from . import costs
    return costs.monthly(conn, request.app.state.cfg, months)


def _filament_warnings(spool: dict | None, body) -> list[str]:
    """Compare what a slice was made for with the spool that's loaded (no-CFS printing)."""
    from .feed import colour_distance
    from .orca import family

    if spool is None:
        return []
    out = []
    used = [i for i, g in enumerate(body.grams) if g and g > 0] or [0]
    name = spool.get("label") or "the loaded spool"
    types = [body.types[i] for i in used if i < len(body.types) and body.types[i]]
    if types and family(types[0]) != family(spool.get("material")):
        out.append(f"Wrong material: sliced for {types[0]}, but {name} ({spool.get('material')}) is loaded.")
    colours = [body.colours[i] for i in used if i < len(body.colours) and body.colours[i]]
    if colours and spool.get("colour_hex") and colour_distance(colours[0], spool["colour_hex"]) > 90:
        out.append(f"Different colour: sliced as {colours[0].upper()}, loaded spool is "
                   f"{(spool.get('colour_name') or spool['colour_hex'])} ({spool['colour_hex'].upper()}).")
    return out


def _check_manual_swaps(conn, body, used: list[int], slot: dict, loaded) -> dict:
    """A multi-colour slice printed from one holder (no CFS): you swap spools by hand. Each
    filament is matched to a spool - the loaded one if it fits, else the best fitting spool in
    stock - and checked for enough filament. Grams of filaments that share a spool add up."""
    stock = inventory.list_spools(conn)
    pool = ([loaded] if loaded else []) + [s for s in stock if not loaded or s["id"] != loaded["id"]]
    entries, warnings, need = [], [], {}
    for n, i in enumerate(used, start=1):
        grams = body.grams[i]
        material = body.types[i] if i < len(body.types) else ""
        colour = body.colours[i] if i < len(body.colours) else ""
        sp = usage.best_spool(pool, material, colour, max_distance=90)
        what = " ".join(x for x in (material, colour.upper()) if x) or f"filament {i + 1}"
        if sp is None:
            warnings.append(f"Filament {n} ({what}, {round(grams)} g): no matching spool in stock.")
            entries.append({"slot_no": 0, "label": f"Filament {n}", "needed_g": grams, "remaining_g": 0.0,
                            "enough": False, "spool_label": "No matching spool"})
            continue
        need[sp["id"]] = need.get(sp["id"], 0.0) + grams
        entries.append({"slot_no": 0, "label": f"Filament {n}", "needed_g": grams, "remaining_g": sp["remaining_g"],
                        "enough": True, "spool_label": sp["label"], "spool_id": sp["id"],
                        "loaded": bool(loaded and sp["id"] == loaded["id"])})
    by_id = {s["id"]: s for s in pool}
    for sid, total in need.items():
        sp = by_id[sid]
        if sp["remaining_g"] < total:
            warnings.append(f"Not enough filament: {sp['label']} has {round(sp['remaining_g'])} g, "
                            f"this print needs {round(total)} g of it.")
            for e in entries:
                if e.get("spool_id") == sid:
                    e["enough"] = False
    first = entries[0] if entries else None
    if loaded is None:
        warnings.append("No spool is loaded in SpoolSync - load the first colour before printing.")
    elif first and not first.get("loaded"):
        warnings.append(f"The loaded spool ({loaded['label']}) isn't filament 1 - load {first['spool_label']} first.")
    ok = all(e["enough"] for e in entries)
    plan = " > ".join(f"{e['label']}: {e['spool_label']}" for e in entries)
    return {"ok": ok, "warnings": warnings, "slots": entries, "manual_swaps": True,
            "info": f"Multi-colour print from one holder ({plan}). At each pause, unload and load the "
                    "next spool - SpoolSync counts each load as a swap."}


class SpoolChoice(BaseModel):
    slots: dict[int, Optional[int]]


@router.get("/print/spools")
def print_spools(request: Request) -> dict:
    """Multi-colour print running: its colours and the spool each is charged to."""
    engine = request.app.state.engine
    return (engine.spool_choices() if engine is not None else None) or {"filaments": []}


@router.post("/print/spools")
def confirm_print_spools(body: SpoolChoice, request: Request, conn=Depends(get_conn)) -> dict:
    engine = request.app.state.engine
    if engine is None or engine.active is None:
        raise HTTPException(409, "no print running")
    for spool_id in body.slots.values():
        if spool_id is not None and inventory.get_spool(conn, spool_id) is None:
            raise HTTPException(404, "spool not found")
    engine.confirm_spools(body.slots)
    # what's in each CFS slot is now known too
    for slot_no, spool_id in body.slots.items():
        if 1 <= slot_no <= 16 and spool_id is not None:
            _assign_slot(conn, slot_no, spool_id)
    return engine.spool_choices() or {"filaments": []}


@router.post("/check")
def check(body: CheckBody, conn=Depends(get_conn)) -> dict:
    positive_grams = [grams for grams in body.grams if grams > 0]
    if not positive_grams:
        return {"ok": True, "slots": []}

    cfs_present = conn.execute(
        "SELECT 1 FROM slots WHERE printer_id = 1 AND slot_no > 0 AND (present = 1 OR spool_id IS NOT NULL) LIMIT 1"
    ).fetchone() is not None

    if not cfs_present:
        total = sum(positive_grams)
        slot = _get_slot(conn, 0)
        spool = slot.get("spool")
        used = [i for i, g in enumerate(body.grams) if g > 0]

        if len(used) > 1:
            return _check_manual_swaps(conn, body, used, slot, spool)

        if spool is None:
            remaining = 0.0
            spool_label = "Empty slot"
            enough = False
        else:
            remaining = spool["remaining_g"]
            spool_label = spool["label"]
            enough = remaining >= total

        warnings = _filament_warnings(spool, body)
        if not enough:
            warnings.insert(0, f"Not enough filament: {spool_label} has {round(remaining)} g, "
                               f"this print needs {round(total)} g." if spool else
                               "No spool is loaded in SpoolSync.")
        return {
            "ok": enough and not any(w.startswith("Wrong material") for w in warnings),
            "warnings": warnings,
            "slots": [
                {
                    "slot_no": 0,
                    "label": slot.get("label", box.slot_label(0)),
                    "needed_g": total,
                    "remaining_g": remaining,
                    "enough": enough,
                    "spool_label": spool_label,
                }
            ],
        }

    entries = []
    by_slot: dict[int, dict] = {}
    slots_for = usage.map_filaments(conn, len(body.grams), body.types, body.colours, names=body.names)

    for index, grams in enumerate(body.grams):
        if grams <= 0:
            continue

        slot_no = slots_for.get(index, index + 1)
        if slot_no in by_slot:  # two filaments from the same slot: add them up
            e = by_slot[slot_no]
            e["needed_g"] += grams
            e["enough"] = e["remaining_g"] >= e["needed_g"] and e["spool_label"] != "Empty slot"
            continue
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
        by_slot[slot_no] = entries[-1]

    warnings = [
        f"Not enough filament in {e['label']}: {e['spool_label']} has {round(e['remaining_g'])} g, "
        f"this print needs {round(e['needed_g'])} g." for e in entries if not e["enough"]
    ]
    return {"ok": all(entry["enough"] for entry in entries), "warnings": warnings, "slots": entries}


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
    parts = config.camera_parts(request.app.state.cfg)
    camera_base, camera_stream = parts if parts is not None else ("", "")

    return {
        "adapter": info.get("adapter", adapter.name),
        "host": info.get("host", ""),
        "port": info.get("port", 0),
        "connected": connected,
        "state": state,
        "filename": filename,
        "progress": progress,
        "camera_url": camera.get("go2rtc_url", ""),
        "camera_base": camera_base,
        "camera_stream": camera_stream,
        "current": engine.status(),
        "external": _printer_external(request),
        "job": _job_info(snap, engine, request),
    }


def _print_warning(engine, request) -> str:
    """A print that doesn't match the loaded spool (no CFS): material family, then colour."""
    status = engine.status() if engine is not None else None
    if not status or not status.get("types"):
        return ""
    conn = db.connect(request.app.state.db_path)
    try:
        spool = _get_slot(conn, 0).get("spool")
    finally:
        conn.close()
    if spool is None:
        return ""

    class _B:  # same shape as CheckBody
        grams = [1.0]
        types = status.get("types") or []
        colours = status.get("colours") or []

    warnings = _filament_warnings(spool, _B)
    return warnings[0] if warnings else ""


def _job_info(snap, engine=None, request=None) -> dict | None:
    """Friendly print info for the dashboard: file name without folders, time printing and an
    estimate of time left (from progress), thumbnail path."""
    if snap is None or not snap.filename:
        return None
    duration = float(getattr(snap, "print_duration", 0.0) or 0.0)
    progress = float(snap.progress or 0.0)
    left = None
    if snap.state == "printing" and progress >= 0.02 and duration > 60:
        left = max(0.0, duration / progress - duration)
    name = snap.filename.rsplit("/", 1)[-1]
    for ext in (".gcode", ".bgcode", ".gco", ".g"):
        if name.lower().endswith(ext):
            name = name[: -len(ext)]
            break
    folder = snap.filename.rsplit("/", 1)[0] if "/" in snap.filename else ""
    return {
        "name": name,
        "folder": folder,
        "path": snap.filename,
        "progress": progress,
        "print_duration": duration,
        "time_left": left,
        "filament_used_m": round(float(getattr(snap, "filament_used_mm", 0.0) or 0.0) / 1000, 2),
        "warning": _print_warning(engine, request) if request is not None and snap.state in ("printing", "paused") else "",
        # for the 3D preview (preview.html?live=1): how far into the file the printer is
        "file_position": int(getattr(snap, "file_position", 0) or 0),
        "file_size": int(getattr(snap, "file_size", 0) or 0),
        "current_layer": int(getattr(snap, "current_layer", 0) or 0),
        "total_layer": int(getattr(snap, "total_layer", 0) or 0),
    }


def _printer_external(request: Request) -> dict | None:
    """What the printer itself says is on the external holder (cached ~20 s)."""
    link = getattr(request.app.state, "creality", None)
    if link is None:
        return None
    try:
        return link.external()
    except Exception:
        return None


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


@router.get("/qr")
def get_qr(request: Request, url: str = Query("")) -> dict:
    if not url:
        raise HTTPException(400, "url required")

    cfg = request.app.state.cfg
    token = cfg.get("api", {}).get("token") or ""
    text = qr.app_link(url, token)
    return {"text": text, "matrix": qr.qr_matrix(text)}


def _enrich_storage_spools(conn, data: dict) -> dict:
    for group in data.get("groups", []):
        for slot in group.get("slots", []):
            if slot.get("spool") is not None:
                slot["spool"] = _spool_with_place(conn, slot["spool"])

    for slot in data.get("standalone", []) + data.get("cfs", []):
        if slot.get("spool") is not None:
            slot["spool"] = _spool_with_place(conn, slot["spool"])

    return data


@router.get("/storage")
def get_storage(conn=Depends(get_conn)) -> dict:
    return _enrich_storage_spools(conn, storage.list_storage(conn))


class GroupOrderBody(BaseModel):
    ids: list[int]


@router.post("/storage/groups/order")
def order_storage_groups(body: GroupOrderBody, conn=Depends(get_conn)) -> dict:
    try:
        storage.reorder_groups(conn, body.ids)
    except ValueError as e:
        raise _storage_http_error(e)
    return storage.list_storage(conn)


@router.post("/storage/groups", status_code=201)
def create_storage_group(body: StorageGroupCreate, conn=Depends(get_conn)) -> dict:
    try:
        return storage.create_group(conn, body.name, body.slots, body.protection, body.slotless,
                                    body.print_from, body.materials, body.required_for)
    except ValueError as e:
        raise _storage_http_error(e)


@router.patch("/storage/groups/{group_id}")
def update_storage_group(group_id: int, body: StorageGroupPatch, conn=Depends(get_conn)) -> dict:
    try:
        return storage.update_group(conn, group_id, body.name, body.protection, body.print_from,
                                    body.materials, body.required_for)
    except ValueError as e:
        raise _storage_http_error(e)


@router.post("/storage/groups/{group_id}/slots", status_code=201)
def add_storage_group_slot(group_id: int, conn=Depends(get_conn)) -> dict:
    try:
        return storage.add_group_slot(conn, group_id)
    except ValueError as e:
        raise _storage_http_error(e)


@router.delete("/storage/groups/{group_id}", status_code=204)
def delete_storage_group(group_id: int, conn=Depends(get_conn)) -> None:
    try:
        storage.delete_group(conn, group_id)
    except ValueError as e:
        raise _storage_http_error(e)


@router.post("/storage/slots", status_code=201)
def create_storage_slot(body: StorageSlotCreate, conn=Depends(get_conn)) -> dict:
    try:
        return storage.create_slot(conn, body.name, body.protection, body.print_from,
                                   body.materials, body.required_for)
    except ValueError as e:
        raise _storage_http_error(e)


@router.patch("/storage/slots/{slot_id}")
def update_storage_slot(slot_id: int, body: StorageSlotPatch, conn=Depends(get_conn)) -> dict:
    try:
        return storage.update_slot(conn, slot_id, body.name, body.protection, body.print_from,
                                   body.materials, body.required_for)
    except ValueError as e:
        raise _storage_http_error(e)


@router.delete("/storage/slots/{slot_id}", status_code=204)
def delete_storage_slot(slot_id: int, conn=Depends(get_conn)) -> None:
    try:
        storage.delete_slot(conn, slot_id)
    except ValueError as e:
        raise _storage_http_error(e)


@router.post("/spools/{spool_id}/move")
def move_spool(spool_id: int, body: MoveBody, conn=Depends(get_conn)) -> dict:
    _spool_or_404(conn, spool_id)
    try:
        result = storage.move_spool(conn, spool_id, body.slot_id, group_id=body.group_id,
                                    cfs_slot=body.cfs_slot)
    except ValueError as e:
        raise _storage_http_error(e)
    return {
        "spool": _spool_with_place(conn, result["spool"]),
        "swapped": _spool_with_place(conn, result["swapped"]),
    }


def _enrich_load_result(conn, result: dict) -> dict:
    out = dict(result)
    for key in ("spool", "displaced", "occupant"):
        if out.get(key) is not None:
            out[key] = _spool_with_place(conn, out[key])
    if out.get("target") is not None:
        out["target"] = _enrich_storage_spools(conn, {"groups": [], "standalone": [dict(out["target"])]})["standalone"][0]
    if out.get("options") is not None:
        out["options"] = _enrich_storage_spools(conn, {"groups": [], "standalone": [dict(o) for o in out["options"]]})["standalone"]
    if out.get("places") is not None:
        out["places"] = _enrich_storage_spools(conn, out["places"])
    return out


@router.post("/spools/{spool_id}/load")
def load_spool(spool_id: int, request: Request, body: Optional[LoadBody] = None,
               conn=Depends(get_conn)) -> dict:
    """Make this spool the one feeding the printer. May answer status 'choose_target' or
    'choose_displaced' - the client asks the user and posts again with the answer."""
    _spool_or_404(conn, spool_id)
    body = body or LoadBody()
    tracker = getattr(request.app.state, "feed", None)
    wait_for_printer = tracker is not None and not body.loaded_on_printer
    try:
        result = storage.load_spool(conn, spool_id, body.target_slot_id, body.displaced,
                                    feed=not wait_for_printer)
    except ValueError as e:
        raise _storage_http_error(e)
    if result.get("status") == "loaded":
        if tracker is not None:
            tracker.our_write()
            if wait_for_printer:
                tracker.set_pending(spool_id)
                result["pending"] = True
            else:
                # "It's already loaded": mark it feeding now and drop any Ready-to-load wait
                tracker.dismiss_ask()
                tracker.cancel_pending()
        result["printer"] = _write_printer_material(request, conn, spool_id)
        result["spool"] = inventory.get_spool(conn, spool_id)
    return _enrich_load_result(conn, result)


def _write_printer_material(request: Request, conn, spool_id: int) -> dict:
    """Set the K2's external-spool filament to this spool, so nothing has to be touched on
    the printer's screen. Skipped (not an error) when there's no Creality link, and never
    while printing."""
    link = getattr(request.app.state, "creality", None)
    if link is None:
        return {"ok": False, "skipped": True, "message": "no Creality link configured"}
    snap = getattr(request.app.state.watcher, "last_snapshot", None)
    if snap is not None and snap.state in ("printing", "paused"):
        return {"ok": False, "skipped": True, "message": "printing - set the filament after the print"}
    spool = inventory.get_spool(conn, spool_id)
    preset = inventory.get_preset(conn, spool["preset_id"]) if spool else None

    # Talking to the printer takes 1-3 s (connect, write, read back), so do it in the background
    # and answer the button straight away. The result is announced on the event bus.
    import threading

    bus = request.app.state.bus

    def write() -> None:
        try:
            result = link.set_external_material(spool, preset)
        except Exception as exc:
            result = {"ok": False, "message": f"printer link error: {type(exc).__name__}"}
        request.app.state.last_printer_write = {"spool_id": spool_id, **result}
        try:
            bus.publish("printer_material", {"spool_id": spool_id, "ok": result.get("ok")})
        except Exception:
            pass

    threading.Thread(target=write, name="printer-material", daemon=True).start()
    return {"ok": None, "queued": True, "message": "setting the printer's filament"}


@router.post("/spools/{spool_id}/unload")
def unload_spool(spool_id: int, body: UnloadBody, conn=Depends(get_conn)) -> dict:
    _spool_or_404(conn, spool_id)
    try:
        return _spool_with_place(conn, storage.unload_spool(conn, spool_id, body.slot_id))
    except ValueError as e:
        raise _storage_http_error(e)


@router.post("/spools/{spool_id}/dried")
def mark_spool_dried(spool_id: int, conn=Depends(get_conn)) -> dict:
    _spool_or_404(conn, spool_id)
    spool = moisture.mark_dried(conn, spool_id)
    if spool is None:
        raise HTTPException(404, "spool not found")
    return _spool_with_place(conn, spool)


def _control_adapter(request: Request):
    if not request.app.state.cfg.get("control", {}).get("enabled", True):
        raise HTTPException(404, "control disabled")
    return request.app.state.adapter


def _control_result(result) -> dict:
    if result is False:
        raise HTTPException(502, "printer command failed")
    return {"ok": True}


def _control_errors(func):
    try:
        return func()
    except ValueError as e:
        raise HTTPException(400, str(e))
    except control.ControlError as e:
        raise HTTPException(e.status, e.message)


@router.get("/control/status")
def control_status(request: Request) -> dict:
    _control_adapter(request)
    status = control.status(request.app.state.adapter)
    macros = request.app.state.cfg.get("control", {}).get("macros") or []
    status["macros"] = [
        macro.get("name")
        for macro in macros
        if isinstance(macro, dict) and macro.get("name")
    ]
    status["heater_auto_off"] = request.app.state.heater_guard.info()
    return status


@router.post("/control/home")
def control_home(body: HomeBody, request: Request) -> dict:
    adapter = _control_adapter(request)
    result = _control_errors(lambda: control.home(adapter, body.axes))
    return _control_result(result)


@router.post("/control/jog")
def control_jog(body: JogBody, request: Request) -> dict:
    adapter = _control_adapter(request)
    result = _control_errors(lambda: control.jog(adapter, body.axis, body.distance))
    return _control_result(result)


@router.post("/control/temp")
def control_temp(body: TempBody, request: Request) -> dict:
    adapter = _control_adapter(request)
    result = _control_errors(lambda: control.set_temp(adapter, body.heater, body.target))
    out = _control_result(result)
    try:
        if float(body.target) > 0:
            request.app.state.heater_guard.arm()
    except (TypeError, ValueError):
        pass
    return out


@router.post("/control/light")
def control_light(body: LightBody, request: Request) -> dict:
    adapter = _control_adapter(request)
    result = _control_errors(lambda: control.set_light(adapter, body.on))
    return _control_result(result)


@router.post("/control/macro")
def control_macro(body: MacroBody, request: Request) -> dict:
    adapter = _control_adapter(request)
    cfg = request.app.state.cfg
    result = _control_errors(lambda: control.run_macro(adapter, cfg, body.name))
    return _control_result(result)


class ExcludeBody(BaseModel):
    name: str


@router.get("/print/objects")
def print_objects(request: Request) -> dict:
    """The running print's labelled parts (Klipper exclude_object), for the 3D view's Skip part."""
    from . import print_objects as po

    return _control_errors(lambda: po.objects(request.app.state.adapter))


@router.post("/print/exclude")
def print_exclude(body: ExcludeBody, request: Request) -> dict:
    """Skip one part for the rest of the print (EXCLUDE_OBJECT NAME=...)."""
    from . import print_objects as po

    adapter = _control_adapter(request)
    return _control_errors(lambda: po.exclude(adapter, body.name))


# ---- self-update (Settings page)
def _updater(request: Request):
    return getattr(request.app.state, "updater", None)


_UPDATES_OFF = {"enabled": False, "reason": "updates are off (fake printer adapter, or not a git copy)"}


@router.get("/system/version")
def system_version(request: Request) -> dict:
    u = _updater(request)
    return u.version() if u is not None else dict(_UPDATES_OFF)


@router.post("/system/check")
def system_check(request: Request) -> dict:
    u = _updater(request)
    return u.check() if u is not None else dict(_UPDATES_OFF)


@router.post("/system/update")
def system_update(request: Request) -> dict:
    u = _updater(request)
    if u is None:
        raise HTTPException(404, _UPDATES_OFF["reason"])
    # fine during a print: the K2 prints on its own and SpoolSync resumes tracking it after the
    # restart (UsageEngine.resume)
    return u.update()


@router.post("/system/rollback")
def system_rollback(request: Request) -> dict:
    u = _updater(request)
    if u is None:
        raise HTTPException(404, _UPDATES_OFF["reason"])
    snap = getattr(request.app.state.watcher, "last_snapshot", None)
    if snap is not None and snap.state in ("printing", "paused"):
        raise HTTPException(409, "printing - roll back after the print")
    return u.rollback()


# ---- the printer's own Load / Unload (Creality link feedState) - see spoolsync/feed.py
def _feed(request: Request):
    tracker = getattr(request.app.state, "feed", None)
    if tracker is None:
        raise HTTPException(404, "no Creality link - load/unload detection is off")
    return tracker


@router.get("/feed")
def feed_status(request: Request, conn=Depends(get_conn)) -> dict:
    tracker = getattr(request.app.state, "feed", None)
    if tracker is None:
        return {"enabled": False}
    out = dict(tracker.status_brief(), enabled=True)
    if out["pending"]:
        out["pending"]["spool"] = _spool_with_place(conn, inventory.get_spool(conn, out["pending"]["spool_id"]))
    if out["ask"]:
        ask = dict(out["ask"])
        ask["suggestions"] = [_spool_with_place(conn, inventory.get_spool(conn, i)) for i in ask["suggestions"]]
        ask["suggestions"] = [x for x in ask["suggestions"] if x]
        out["ask"] = ask
    return out


@router.delete("/feed/pending")
def feed_cancel_pending(request: Request) -> dict:
    _feed(request).cancel_pending()
    return {"ok": True}


@router.delete("/feed/ask")
def feed_dismiss_ask(request: Request) -> dict:
    _feed(request).dismiss_ask()
    return {"ok": True}


@router.post("/feed/undo")
def feed_undo(request: Request, conn=Depends(get_conn)) -> dict:
    """Undo an automatic pick: put back the spool that was feeding before."""
    tracker = _feed(request)
    ev = tracker.last_event or {}
    if not ev.get("spool_id"):
        raise HTTPException(400, "nothing to undo")
    storage.set_feeding(conn, ev.get("undo_spool_id"))
    tracker.last_event = dict(ev, message="Undone.", spool_id=None, undo_spool_id=None)
    return {"ok": True}


# ---- printer files (Files tab) ---------------------------------------------------------

def _files(request: Request):
    files = getattr(request.app.state, "files", None)
    if files is None:
        raise HTTPException(503, "files not available")
    return files


def _files_call(fn, *args):
    from .files import FilesError

    try:
        return fn(*args)
    except FilesError as e:
        raise HTTPException(e.status, str(e))


def _printing(request: Request) -> bool:
    snap = getattr(request.app.state.watcher, "last_snapshot", None)
    return bool(snap and snap.state in ("printing", "paused"))


class FileMoveBody(BaseModel):
    source: str
    dest: str


class FilePathBody(BaseModel):
    path: str


@router.get("/files")
def files_list(request: Request, path: str = Query("")) -> dict:
    files = _files(request)
    out = _files_call(files.list, path)
    out["kind"] = files.kind
    out["printing"] = _printing(request)
    out["keep_on_printer"] = int((request.app.state.cfg.get("files") or {}).get("keep_on_printer") or 0)
    out["last_tidy"] = getattr(files, "last_trim", None) or None
    return out


@router.post("/files/keep")
def files_keep(body: dict, request: Request) -> dict:
    """Set how many files stay on the printer (0 = all). Takes effect without a restart."""
    try:
        keep = int(body.get("keep_on_printer"))
    except (TypeError, ValueError):
        raise HTTPException(400, "keep_on_printer must be a whole number")
    if keep < 0 or keep > 10000:
        raise HTTPException(400, "keep_on_printer must be 0-10000")
    cfg = config.deep_merge(request.app.state.cfg, {"files": {"keep_on_printer": keep}})
    config.save_config(request.app.state.config_path, cfg)
    request.app.state.cfg = cfg
    return {"keep_on_printer": keep}


@router.post("/files/tidy")
async def files_tidy(request: Request) -> dict:
    """Make the printer hold the newest N files now (0 = put everything back); same as the
    10-minute background job."""
    from .library import recent_prints

    keep = int((request.app.state.cfg.get("files") or {}).get("keep_on_printer") or 0)
    if _printing(request):
        raise HTTPException(409, "printing - tidy up after the print")
    files = _files(request)
    if not hasattr(files, "trim"):
        raise HTTPException(503, "archiving not available")

    def run():
        c = db.connect(request.app.state.db_path)
        try:
            return files.trim(keep, recent_prints(c))
        finally:
            c.close()

    return await asyncio.to_thread(run)


@router.get("/files/thumb")
def files_thumb(request: Request, path: str = Query(...), v: str = Query("")):
    from fastapi.responses import Response

    found = _files_call(_files(request).thumbnail, path)
    if not found:
        raise HTTPException(404, "no thumbnail")
    data, ctype = found
    # cache only versioned URLs (?v=modified-size): a re-upload with the same name changes v
    return Response(data, media_type=ctype, headers={"Cache-Control": "max-age=86400" if v else "no-cache"})


@router.get("/files/meta")
def files_meta(request: Request, path: str = Query(...)) -> dict:
    return _files_call(_files(request).metadata, path)


@router.get("/files/download")
def files_download(request: Request, path: str = Query(...)):
    from fastapi.responses import Response
    from urllib.parse import quote as _q

    data = _files_call(_files(request).download, path)
    name = path.rsplit("/", 1)[-1]
    return Response(data, media_type="application/octet-stream",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{_q(name)}"})


@router.get("/files/gcode")
def files_gcode(request: Request, path: str = Query(...), v: str = Query("")):
    """The whole gcode for the 3D preview (preview.html), gzipped when the browser accepts it
    (gcode shrinks ~4x, so phones on Wi-Fi get it much sooner). X-Gcode-Size = the real size, for
    the progress bar. Versioned URLs (?v=modified-size) may be cached by the browser."""
    import gzip

    from fastapi.responses import Response

    data = _files_call(_files(request).download, path)
    headers = {"X-Gcode-Size": str(len(data)), "Cache-Control": "private, max-age=604800" if v else "no-cache",
               "Vary": "Accept-Encoding"}
    if "gzip" in request.headers.get("accept-encoding", "").lower() and len(data) > 1024:
        data = gzip.compress(data, compresslevel=1)
        headers["Content-Encoding"] = "gzip"
    return Response(data, media_type="text/plain; charset=utf-8", headers=headers)


@router.post("/files/upload")
async def files_upload(request: Request):
    form = await request.form()
    folder = str(form.get("path") or "")
    uploads = [v for k, v in form.multi_items() if k == "file" and hasattr(v, "filename")]
    if not uploads:
        raise HTTPException(400, "no file")
    files = _files(request)
    done = []
    for up in uploads:
        done.append(await asyncio.to_thread(_files_call, files.upload, folder, up.filename, up.file))
    return {"uploaded": done}


# ---- "Pull now": ask the PC helper (orca/spoolsync-orca-sync.py) to send its gcode folder now.
# The helper polls GET /files/pull every few seconds; it runs the folder sync at once when the
# request number went up, then reports back with POST /files/pull/done.
def _pull_state(request: Request) -> dict:
    st = getattr(request.app.state, "pc_pull", None)
    if st is None:
        st = request.app.state.pc_pull = {"request": 0, "requested_at": None, "done": 0, "result": None,
                                          "helper_seen": None}
    return st


@router.post("/files/pull")
def files_pull_request(request: Request) -> dict:
    st = _pull_state(request)
    st["request"] += 1
    st["requested_at"] = datetime.now().isoformat(timespec="seconds")
    return _pull_status(st)


def _pull_status(st: dict) -> dict:
    import time as _t

    seen = st.get("helper_seen")
    return {"request": st["request"], "done": st["done"], "result": st["result"],
            "helper_online": bool(seen and _t.time() - seen < 90)}


@router.get("/files/pull")
def files_pull_status(request: Request, helper: int = Query(0)) -> dict:
    import time as _t

    st = _pull_state(request)
    if helper:
        st["helper_seen"] = _t.time()
    return _pull_status(st)


class PullDone(BaseModel):
    request: int
    uploaded: int = 0
    already_there: int = 0
    removed: int = 0         # moved or deleted on the PC, so removed here
    failed: int = 0
    errors: list[str] = []
    gone: list[str] = []     # gone from the PC but kept here until the Files tab's question is answered


@router.post("/files/pull/done")
def files_pull_done(body: PullDone, request: Request) -> dict:
    import time as _t

    st = _pull_state(request)
    st["helper_seen"] = _t.time()
    st["done"] = max(st["done"], body.request)
    st["result"] = {**body.model_dump(), "at": datetime.now().isoformat(timespec="seconds")}
    return _pull_status(st)


@router.post("/files/folder", status_code=201)
def files_mkdir(body: FilePathBody, request: Request) -> dict:
    _files_call(_files(request).mkdir, body.path)
    return {"path": body.path}


@router.post("/files/move")
def files_move(body: FileMoveBody, request: Request) -> dict:
    _files_call(_files(request).move, body.source, body.dest)
    return {"source": body.source, "dest": body.dest}


@router.delete("/files")
def files_delete(request: Request, path: str = Query(...), dir: int = Query(0)) -> dict:
    snap = getattr(request.app.state.watcher, "last_snapshot", None)
    if _printing(request) and snap and snap.filename and (
        snap.filename == path.strip("/") or (dir and snap.filename.startswith(path.strip("/") + "/"))
    ):
        raise HTTPException(409, "that file is printing")
    _files_call(_files(request).delete, path, bool(dir))
    return {"deleted": path}


class FilePrintBody(BaseModel):
    path: str
    slots: dict[int, int] = {}   # filament index -> CFS slot, as confirmed in the print dialog


@router.post("/files/print")
def files_print(body: FilePrintBody, request: Request) -> dict:
    if _printing(request):
        raise HTTPException(409, "the printer is already printing")
    if body.slots:
        usage.plan_mapping(body.path, body.slots)
    link = getattr(request.app.state, "creality", None)
    if body.slots and link is not None:
        # the chosen CFS slots go to the printer too (colorMatch + multiColorPrint); a plain
        # Moonraker start has no mapping and the K2 printed every colour from one slot (Jake, 1 Dec)
        files = _files(request)
        path = _files_call(files.ensure_on_printer, body.path) if hasattr(files, "ensure_on_printer") else body.path
        try:
            sent = link.start_multicolour(path, body.slots)
        except ValueError as exc:
            raise HTTPException(409, f"{exc}; open the CFS on the printer, then try again")
        except Exception as exc:
            raise HTTPException(502, f"couldn't start the print on the printer ({type(exc).__name__})")
        return {"printing": body.path, "color_match": sent}
    _files_call(_files(request).print, body.path)
    return {"printing": body.path}


def _printer_cfs(request: Request) -> dict[int, dict]:
    """What the K2 itself reports in each CFS slot (type, colour, brand), or {} if unknown."""
    from spoolsync.creality_link import cfs_materials

    link = getattr(request.app.state, "creality", None)
    if link is None:
        return {}
    try:
        reported = cfs_materials(link.state(max_age=15))
    except Exception:
        return {}
    return {n: m for n, m in reported.items() if m.get("colour_hex") and m.get("type") and m.get("state") != 0}


@router.get("/files/print-check")
def files_print_check(request: Request, path: str = Query(...), conn=Depends(get_conn)) -> dict:
    """The file's own filaments next to what's loaded in the CFS, for the Print dialog: each
    filament gets the CFS slot whose loaded filament matches (profile name, else type + colour).
    'Loaded' is what the K2 reports when it can be asked, else SpoolSync's slots."""
    from spoolsync import gcode_meta
    from spoolsync.feed import colour_distance
    from spoolsync.gcode import parse_gcode_usage
    from spoolsync.orca import family

    files = _files(request)
    try:
        head, tail = _files_call(files.read_ends, path, gcode_meta.HEAD_BYTES, gcode_meta.TAIL_BYTES)
    except HTTPException:
        raise
    text_head, text_tail = head.decode("utf-8", "replace"), tail.decode("utf-8", "replace")
    meta = gcode_meta.parse(text_head, text_tail)
    names = parse_gcode_usage(text_head + "\n" + text_tail).get("names") or []
    colours = meta.get("filament_colours") or []
    types = meta.get("filament_types") or []
    grams = meta.get("filament_grams") or []
    count = max(len(colours), len(types), len(grams))
    used = [i for i in range(count) if not grams or (i < len(grams) and grams[i] > 0)]

    spools = {}
    for row in conn.execute("SELECT slot_no, spool_id FROM slots WHERE printer_id = 1 AND slot_no BETWEEN 1 AND 16"
                            " AND spool_id IS NOT NULL").fetchall():
        sp = inventory.get_spool(conn, row["spool_id"])
        if sp is not None:
            spools[int(row["slot_no"])] = sp
    printer = _printer_cfs(request)
    source = "printer" if printer else "spoolsync"
    if printer:
        loaded = {n: {"material": m["type"], "colour_hex": m["colour_hex"], "vendor": m.get("vendor") or "",
                      "name": m.get("name") or ""} for n, m in printer.items()}
    else:
        loaded = {n: {"material": sp.get("material") or "", "colour_hex": sp.get("colour_hex") or "",
                      "vendor": sp.get("brand") or "", "name": ""} for n, sp in spools.items()}
    profile_of = usage._profile_names(conn, spools) if spools else {}
    mapping = usage.assign_slots(count, types, colours, names, loaded, profile_of) if count else {}

    def slot_info(n):
        m = loaded.get(n)
        sp = spools.get(n)
        return {"slot_no": n, "label": box.slot_label(n),
                "colour_hex": (m or {}).get("colour_hex", ""), "type": (m or {}).get("material", ""),
                "vendor": (m or {}).get("vendor", ""),
                "spool": {"id": sp["id"], "label": sp.get("label") or ""} if sp else None}

    rows = []
    for i in used:
        n = mapping.get(i, i + 1)
        want_c = colours[i] if i < len(colours) else ""
        want_t = types[i] if i < len(types) else ""
        m = loaded.get(n)
        match = bool(m) and (not want_t or family(want_t) == family(m["material"])) and \
            (not want_c or colour_distance(want_c, m["colour_hex"]) <= usage.SAME_COLOUR)
        rows.append({"index": i, "colour": want_c, "type": want_t,
                     "name": names[i] if i < len(names) else "",
                     "grams": round(grams[i], 1) if i < len(grams) else None,
                     "slot_no": n, "match": match})
    return {"path": path, "source": source, "filaments": rows,
            "slots": [slot_info(n) for n in sorted(set(loaded) | set(spools))]}


# ---- filament catalogue (SpoolmanDB) for auto-fill -----------------------------------------

def _catalog(request: Request):
    cat = getattr(request.app.state, "catalog", None)
    if cat is None:
        raise HTTPException(503, "filament database not available")
    return cat


@router.get("/catalog/search")
def catalog_search(request: Request, q: str = Query(""), brand: str = Query(""),
                   material: str = Query(""), limit: int = Query(40, ge=1, le=200)) -> list[dict]:
    return _catalog(request).search(q, brand, material, limit)


@router.get("/catalog/status")
def catalog_status(request: Request) -> dict:
    cat = _catalog(request)
    return {**cat.status(), "brand_list": cat.brands()}


@router.post("/catalog/refresh")
async def catalog_refresh(request: Request) -> dict:
    try:
        return await asyncio.to_thread(_catalog(request).refresh)
    except Exception as e:
        raise HTTPException(502, f"couldn't update the filament database: {e}")


class CatalogUseBody(BaseModel):
    net_g: Optional[float] = None


@router.post("/catalog/{row_id}/preset")
def catalog_preset(row_id: int, request: Request, body: CatalogUseBody | None = None,
                   conn=Depends(get_conn)) -> dict:
    """The preset for a catalogue filament: an existing one with the same name, else a new one
    filled from the database (weights, temps, density; CFS code copied from a preset of the
    same material, marked unverified)."""
    row = _catalog(request).get(row_id)
    if row is None:
        raise HTTPException(404, "not in the filament database")
    net, empty = row["net_weight_g"], row["spool_weight_g"]
    if body and body.net_g:
        match = next((w for w in row["weights"] if w["net_g"] == body.net_g), None)
        if match:
            net, empty = match["net_g"], match["spool_g"]
    name = row["preset_name"] if net == 1000 else f"{row['preset_name']} {net / 1000:g} kg"
    for preset in inventory.list_presets(conn):
        if (preset.get("name") or "").strip().lower() == name.lower() or (
            preset.get("catalog_key") == row["key"] and preset.get("net_weight_g") == net
        ):
            if not preset.get("catalog_key"):
                preset = inventory.update_preset(conn, preset["id"], {"catalog_key": row["key"]})
            return {"preset": preset, "created": False, "filament": row}
    data = {
        "catalog_key": row["key"],
        "name": name, "brand": row["brand"], "material": row["material"],
        "colour_hex": row["colour_hex"] or "#FFFFFF", "density_g_cm3": row["density"] or 1.24,
        "net_weight_g": net, "spool_weight_g": empty, "nozzle_temp": row["nozzle_temp"],
        "bed_temp": row["bed_temp"], "cfs_verified": False,
    }
    try:
        preset = inventory.create_preset(conn, data)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"preset": preset, "created": True, "filament": row}



# ---- colours of a preset: every database colour of its product line + the user's own -------

def _preset_or_404(conn, preset_id: int) -> dict:
    preset = inventory.get_preset(conn, preset_id)
    if preset is None:
        raise HTTPException(404, "preset not found")
    return preset


@router.get("/presets/{preset_id}/colours")
def preset_colours(preset_id: int, request: Request, conn=Depends(get_conn)) -> dict:
    preset = _preset_or_404(conn, preset_id)
    cat = getattr(request.app.state, "catalog", None)
    key = preset.get("catalog_key") or ""
    guessed = False
    if not key and cat is not None:
        key = cat.guess_line(preset.get("name", ""), preset.get("brand", ""), preset.get("material", ""))
        if key:
            inventory.update_preset(conn, preset_id, {"catalog_key": key})
            guessed = True
    database = []
    if key and cat is not None:
        for r in cat.line_rows(key):
            database.append({"name": r["colour_name"], "hex": r["colour_hex"], "hexes": r["colour_hexes"],
                             "finish": r["finish"], "style": r["colour_style"], "source": "database"})
    database.sort(key=lambda c: c["name"].lower())
    return {"preset_id": preset_id, "catalog_key": key, "linked_automatically": guessed,
            "line": cat._line_name(key) if key and cat is not None else "",
            "colours": database, "user": inventory.list_user_colours(conn, preset_id)}


class UserColourBody(BaseModel):
    name: str
    hex: str
    finish: str = ""
    style: str = ""
    hexes: Optional[list[str]] = None


@router.post("/presets/{preset_id}/colours", status_code=201)
def add_preset_colour(preset_id: int, body: UserColourBody, conn=Depends(get_conn)) -> dict:
    _preset_or_404(conn, preset_id)
    try:
        return inventory.add_user_colour(conn, preset_id, body.name, body.hex, body.finish, body.style, body.hexes)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.delete("/presets/{preset_id}/colours/{colour_id}", status_code=204)
def delete_preset_colour(preset_id: int, colour_id: int, conn=Depends(get_conn)):
    if not inventory.delete_user_colour(conn, preset_id, colour_id):
        raise HTTPException(404, "colour not found")


@router.get("/catalog/lines")
def catalog_lines(request: Request, q: str = Query("")) -> list[dict]:
    return _catalog(request).lines(q)



# ---- OrcaSlicer filament profiles + PC tools -------------------------------------------------

def _orca_mix_temps(request: Request) -> bool:
    return bool(request.app.state.cfg.get("orca", {}).get("mix_temps", True))


@router.get("/orca/profiles")
def orca_profiles(request: Request, conn=Depends(get_conn)) -> dict:
    from . import orca

    return orca.build(conn, _orca_mix_temps(request))


@router.get("/orca/profiles.zip")
def orca_profiles_zip(request: Request, conn=Depends(get_conn)):
    import io as _io
    import json as _json
    import zipfile
    from fastapi.responses import Response
    from . import orca

    data = orca.build(conn, _orca_mix_temps(request))
    buf = _io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in data["profiles"]:
            z.writestr(p["file"], _json.dumps(p["json"], indent=4))
            z.writestr(p["file"][:-5] + ".info", p["info"])
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="spoolsync-orca-filaments.zip"'})


@router.get("/orca/bases")
def orca_bases() -> list[str]:
    from . import orca

    return sorted(orca.BASES)


@router.get("/orca/setup")
def orca_setup(request: Request) -> dict:
    """Addresses for the Orca setup card. Orca and the PC scripts must use the LAN address
    (they can't get through the Google sign-in), so work it out even when the page came via it."""
    import socket

    host = request.url.hostname or ""
    lan = ""
    if re.fullmatch(r"\d+\.\d+\.\d+\.\d+", host) or host in ("localhost",):
        lan = f"{request.url.scheme}://{host}:{request.url.port or 80}"
    else:
        try:
            target = request.app.state.cfg.get("printer", {}).get("host") or "192.168.0.1"
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.connect((target, 9))
                lan = f"http://{sock.getsockname()[0]}:8000"
        except OSError:
            lan = ""
    return {"lan_url": lan, "printer_host": request.app.state.cfg.get("printer", {}).get("host", ""),
            "token_set": bool(request.app.state.cfg.get("api", {}).get("token"))}


# ---- timelapses (copied from the K2) -----------------------------------------------------------

def _timelapse_dir(request: Request):
    from pathlib import Path

    return Path(request.app.state.db_path).parent / "timelapses"


@router.get("/timelapses")
def timelapses_list(request: Request, conn=Depends(get_conn)) -> dict:
    from . import timelapse as tl

    copier = getattr(request.app.state, "timelapse", None)
    return {"enabled": copier is not None, "items": tl.list_local(conn),
            "last_sync": getattr(copier, "last", None) if copier else None}


@router.post("/timelapses/sync")
async def timelapses_sync(request: Request) -> dict:
    copier = getattr(request.app.state, "timelapse", None)
    if copier is None:
        raise HTTPException(400, "timelapse copying is off (needs the real printer)")

    def run():
        c = db.connect(request.app.state.db_path)
        try:
            return copier.sync(c)
        finally:
            c.close()

    return await asyncio.to_thread(run)


@router.get("/timelapses/{tl_id}/video")
def timelapse_video(tl_id: int, request: Request, download: int = Query(0), conn=Depends(get_conn)):
    from fastapi.responses import FileResponse

    row = conn.execute("SELECT file, remote_name FROM timelapses WHERE id = ?", (tl_id,)).fetchone()
    path = _timelapse_dir(request) / row[0] if row else None
    if path is None or not path.is_file():
        raise HTTPException(404, "timelapse not found")
    media = "video/mp4" if path.suffix.lower() == ".mp4" else "application/octet-stream"
    return FileResponse(path, media_type=media, filename=row[1] if download else None,
                        content_disposition_type="attachment" if download else "inline")


@router.delete("/timelapses/{tl_id}", status_code=204)
def timelapse_delete(tl_id: int, request: Request, conn=Depends(get_conn)):
    row = conn.execute("SELECT file FROM timelapses WHERE id = ?", (tl_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "timelapse not found")
    (_timelapse_dir(request) / row[0]).unlink(missing_ok=True)
    with conn:
        conn.execute("DELETE FROM timelapses WHERE id = ?", (tl_id,))
