from __future__ import annotations

from dataclasses import dataclass, field

from spoolsync import tagcodec


@dataclass
class SlotReading:
    slot_no: int
    present: bool
    material_code: str = ""
    material_name: str = ""
    colour_hex: str = ""
    vendor_code: str = ""
    serial: str = ""
    remaining_m: float | None = field(default=None)
    raw_tag: str = ""

    def tag_key(self) -> str:
        return self.raw_tag or f"{self.material_code}|{self.material_name}|{self.colour_hex}|{int(self.present)}"


def slot_label(slot_no: int) -> str:
    if slot_no == 0:
        return "Side"
    return f"{(slot_no - 1) // 4 + 1}{'ABCD'[(slot_no - 1) % 4]}"


def _list_value(values, index: int, default=""):
    if isinstance(values, list) and index < len(values):
        value = values[index]
        if value is not None:
            return value
    return default


def _material_code(value) -> str:
    if value is None:
        return ""
    return str(value)


def _colour_hex(value) -> str:
    if value is None:
        return ""
    text = str(value)
    if len(text) > 1:
        return "#" + text[1:].upper()
    return text.upper()


def _remaining_m(value) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_flat(box: dict) -> dict:
    slots: list[SlotReading] = []
    for index, entry in enumerate(box["slots"]):
        if not isinstance(entry, dict):
            continue

        slot_no = 0 if entry.get("external") else index + 1
        material = entry.get("material", "")
        if material is None or material == "None":
            material_name = ""
        else:
            material_name = str(material)

        slots.append(
            SlotReading(
                slot_no=slot_no,
                present=bool(entry.get("present")),
                material_code="",
                material_name=material_name,
                colour_hex=str(entry.get("color", "")).upper(),
                vendor_code="",
                serial="",
                remaining_m=None,
                raw_tag="",
            )
        )

    loaded = box.get("loaded_slot")
    loaded_slot = loaded + 1 if isinstance(loaded, int) and not isinstance(loaded, bool) else None
    return {"slots": slots, "loaded_slot": loaded_slot}


def _parse_stock(box: dict) -> dict:
    slots: list[SlotReading] = []

    for unit_no in range(1, 5):
        unit = box.get(f"T{unit_no}")
        if not isinstance(unit, dict):
            continue

        vender = unit.get("vender")
        if not isinstance(vender, list):
            continue

        if unit.get("state") in ("None", "-1"):
            continue

        material_type = unit.get("material_type")
        color_value = unit.get("color_value")
        remain_len = unit.get("remain_len")

        for i in range(4):
            v = vender[i] if i < len(vender) else "none"
            present = False
            raw_tag = ""
            vendor_code = ""
            serial = ""

            if isinstance(v, str):
                lowered = v.lower()
                if lowered in ("none", ""):
                    present = False
                elif lowered == "unknown":
                    present = True
                elif len(v) == 40:
                    present = True
                    raw_tag = v
                    try:
                        fields = tagcodec.split_fields(v)
                    except ValueError:
                        fields = {}
                    vendor_code = str(fields.get("vendor", ""))
                    serial = str(fields.get("serial", ""))
                else:
                    present = True

            slots.append(
                SlotReading(
                    slot_no=(unit_no - 1) * 4 + i + 1,
                    present=present,
                    material_code=_material_code(_list_value(material_type, i, "")),
                    material_name="",
                    colour_hex=_colour_hex(_list_value(color_value, i, "")),
                    vendor_code=vendor_code,
                    serial=serial,
                    remaining_m=_remaining_m(_list_value(remain_len, i, None)),
                    raw_tag=raw_tag,
                )
            )

    return {"slots": slots, "loaded_slot": None}


def _box_meta(box: dict) -> dict:
    meta: dict = {}
    for key in ("state", "filament", "auto_refill", "map", "same_material"):
        if key in box:
            meta[key] = box[key]
    return meta


def parse_box(box: dict | None) -> dict:
    if not isinstance(box, dict) or not box:
        return {"slots": [], "loaded_slot": None, "meta": {}}

    if isinstance(box.get("slots"), list):
        result = _parse_flat(box)
        result["meta"] = _box_meta(box)
        return result

    result = _parse_stock(box)
    result["meta"] = _box_meta(box)
    return result
