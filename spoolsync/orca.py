"""OrcaSlicer filament profiles made from SpoolSync's spools and presets.

One profile per filament in stock (preset + colour, like the Spools page "In stock" groups) plus
"SS - Loaded spool" for whatever is feeding the printer now. Each is an Orca *user* preset
that inherits one of Orca's built-in Creality K2 profiles and overrides colour, temperatures,
density and the preset's own tuning (Presets page -> Orca settings). The PC sync script
(orca/spoolsync-orca-sync.py) writes them into Orca's user filament folder.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
from functools import lru_cache
from pathlib import Path

from . import inventory

PREFIX = "SS - "
OLD_PREFIXES = ("SpoolSync - ",)  # earlier names: the PC helper removes these
ORCA_VERSION = "2.3.0.4"

# Orca's built-in K2 profiles (name -> setting_id), used as the base a profile inherits from.
BASES = {
    "Generic PLA @K2-all": "WD6bTDOOwBE72RaU",
    "Generic PLA-Silk @K2-all": "VhDF33Mt4h0SUIZH",
    "Generic PLA Matte @Creality K2-all": "VVcXNl0Y6B0mLlrb",
    "Generic PLA High Speed @Creality K2-all": "Lxp4EwuEZKFHZXWR",
    "Generic PLA-CF @K2-all": "Vp7iPE7R08sUpbNM",
    "Generic PETG @K2-all": "7iDx59I7g14YDF8w",
    "Generic PETG-CF @K2-all": "LrzCY2ZsMGzQ9hZW",
    "Generic PETG-GF @K2-all": "mirtPgYBmAcUOLCg",
    "Generic PET @K2-all": "K7DNfNNpWlGriQip",
    "Generic ABS @K2-all": "v8K9u7osBIzsrQCh",
    "Generic ASA @K2-all": "nmVYYCCRebt7sRKj",
    "Generic TPU @K2-all": "sjSoPLBLcYw8AJKV",
    "Generic PA @K2-all": "gxCrQfCHpKO4p5IT",
    "Generic PAHT-CF @K2-all": "OK8a49qQ1ooSpYKe",
    "Generic PP @K2-all": "dMhTxpF3ipepME4p",
    "Generic PVA @K2-all": "8ZOmE6qGjxxL8H0b",
    "Generic BVOH @K2-all": "appeb6xRpTFbyGsM",
}

# Tuning a preset can carry (Presets page -> Orca settings). key -> (Orca option, kind)
TUNING = {
    "first_layer_nozzle": ("nozzle_temperature_initial_layer", "int"),
    "first_layer_bed": (None, "int"),
    "flow_ratio": ("filament_flow_ratio", "float"),
    "pressure_advance": ("pressure_advance", "float"),
    "max_volumetric_speed": ("filament_max_volumetric_speed", "float"),
    "fan_min": ("fan_min_speed", "int"),
    "fan_max": ("fan_max_speed", "int"),
    "retraction_length": ("filament_retraction_length", "float"),
    "retraction_speed": ("filament_retraction_speed", "float"),
    "cost_per_kg": ("filament_cost", "float"),
    "fan_off_first_layers": ("close_fan_the_first_x_layers", "int"),
    "overhang_fan": ("overhang_fan_speed", "int"),
    "z_hop": ("filament_z_hop", "float"),
}
NOTES_MAX = 2000
PLATES = ("hot_plate_temp", "textured_plate_temp", "cool_plate_temp", "eng_plate_temp")


def family(material: str) -> str:
    """Material family for comparing a slice with a spool: PLA+ / Silk PLA / HTPLA -> PLA,
    TPU-95A -> TPU, PETG-CF stays PETG-CF."""
    m = " ".join(str(material or "").upper().split())
    m = re.sub(r"^(SILK|MATTE?|HS|HIGH SPEED|RAPID|HYPER|HT)\s*", "", m)
    m = re.sub(r"\s*(SILK|MATTE?|HS|HIGH SPEED|RAPID)$", "", m)
    if m.startswith("HTPLA"):
        m = "PLA" + m[5:]
    if m.startswith("TPU") or m.startswith("TPE"):
        return "TPU"
    if m.startswith("NYLON"):
        m = "PA" + m[5:]
    m = re.sub(r"^PA\d+", "PA", m)
    m = m.replace("+", "").strip()
    return m or "PLA"


def orca_type(material: str) -> str:
    f = family(material)
    return f if f in ("PLA", "PETG", "ABS", "ASA", "TPU", "PA", "PET", "PC", "PP", "PVA", "BVOH", "HIPS", "PCTG",
                      "PLA-CF", "PETG-CF", "PA-CF", "PAHT-CF", "PET-CF", "ABS-GF", "PETG-GF") else "PLA"


def default_base(material: str, finish: str = "", name: str = "") -> str:
    f = family(material)
    text = f"{name} {material}".lower()
    if f == "PLA":
        if finish == "silk" or "silk" in text:
            return "Generic PLA-Silk @K2-all"
        if finish == "matte" or "matt" in text:
            return "Generic PLA Matte @Creality K2-all"
        if "high speed" in text or "rapid" in text or " hs" in text or "hyper" in text:
            return "Generic PLA High Speed @Creality K2-all"
        return "Generic PLA @K2-all"
    return {
        "PLA-CF": "Generic PLA-CF @K2-all", "PETG": "Generic PETG @K2-all", "PCTG": "Generic PETG @K2-all",
        "PETG-CF": "Generic PETG-CF @K2-all", "PETG-GF": "Generic PETG-GF @K2-all", "PET": "Generic PET @K2-all",
        "ABS": "Generic ABS @K2-all", "ASA": "Generic ASA @K2-all", "TPU": "Generic TPU @K2-all",
        "PA": "Generic PA @K2-all", "PA-CF": "Generic PAHT-CF @K2-all", "PAHT-CF": "Generic PAHT-CF @K2-all",
        "PP": "Generic PP @K2-all", "PVA": "Generic PVA @K2-all", "BVOH": "Generic BVOH @K2-all",
    }.get(f, "Generic PLA @K2-all")


@lru_cache(maxsize=1)
def _bases() -> dict:
    """Orca's K2 generic profiles with their inherits chain resolved (orca_data/k2_bases.json),
    so SpoolSync profiles can be standalone ("root") presets with their own filament_id - Orca's
    Load AMS matches a slot's filament_id only against root presets."""
    path = Path(__file__).resolve().parent / "orca_data" / "k2_bases.json"
    return json.loads(path.read_text(encoding="utf-8"))["bases"]


def filament_id(profile_name: str) -> str:
    """Stable id for a SpoolSync profile, in the form Orca gives user-made filaments ("P" + 7)."""
    return "P" + hashlib.md5(profile_name.encode("utf-8")).hexdigest()[:7]


def parse_tuning(value) -> dict:
    if isinstance(value, dict):
        data = value
    else:
        try:
            data = json.loads(value or "{}")
        except (TypeError, ValueError):
            data = {}
    out = {}
    if isinstance(data.get("inherits"), str) and data["inherits"].strip():
        out["inherits"] = data["inherits"].strip()
    if isinstance(data.get("notes"), str) and data["notes"].strip():
        out["notes"] = data["notes"].strip()[:NOTES_MAX]
    for key, (_, kind) in TUNING.items():
        v = data.get(key)
        if v is None or v == "":
            continue
        try:
            out[key] = int(round(float(v))) if kind == "int" else float(v)
        except (TypeError, ValueError):
            raise ValueError(f"orca.{key}")
    return out


def profile_name(colour: str, preset: dict) -> str:
    """Type first so Orca's cut-off filament boxes still show it, then colour + the rest of the
    preset name, brand at the end: "PETG Black Matte Rapid · Sunlu" (Jake, 18 Dec). The rest is
    the preset name without the brand or the type (it keeps product lines like Rapid / HS that
    Orca tuning differs on); words the colour name already has are left out ("PLA Silk Silver",
    not "PLA Silk Silver Silk")."""
    brand = (preset.get("brand") or "").strip()
    material = (preset.get("material") or "").strip()
    colour_words = {w.lower() for w in colour.split()}
    name_words = (preset.get("name") or preset.get("material") or "").split()
    if brand and [w.lower() for w in name_words[:len(brand.split())]] == brand.lower().split():
        name_words = name_words[len(brand.split()):]  # brand at the start ("Elegoo Inc PLA")
    words = [w for w in name_words if w.lower() != brand.lower() and w.lower() not in colour_words]
    words = [w for w in words if w.lower() != material.lower()]
    lead = [material] if material and material.lower() not in colour_words else []
    name = " ".join([*lead, colour.strip(), *words]).strip()
    return f"{name} · {brand}" if brand and name else (name or brand)


def _safe(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|]+', "-", " ".join(name.split())).strip(" .-")[:120]


def _s(v) -> list[str]:
    if isinstance(v, float):
        v = f"{v:.4f}".rstrip("0").rstrip(".")
    return [str(v)]


def profile(name: str, preset: dict, colour_hex: str, finish: str, note: str) -> dict:
    tuning = parse_tuning(preset.get("orca"))
    base = tuning.get("inherits") or default_base(preset.get("material", ""), finish, preset.get("name", ""))
    full = PREFIX + name
    p = dict(_bases().get(base, {}))
    p.update({
        "type": "filament",
        "name": full,
        "filament_settings_id": [full],
        "filament_id": filament_id(full),
        "from": "User",
        "inherits": "",
        "is_custom_defined": "0",
        "version": ORCA_VERSION,
        "compatible_printers": [],
        "compatible_printers_condition": "",
        "filament_type": [orca_type(preset.get("material", ""))],
        "filament_vendor": [preset.get("brand") or "Generic"],
        "default_filament_colour": [(colour_hex or "#FFFFFF").upper()],
        "filament_diameter": _s(float(preset.get("diameter_mm") or 1.75)),
        "filament_density": _s(float(preset.get("density_g_cm3") or 1.24)),
        "filament_notes": [(tuning["notes"] + "\n\n" if tuning.get("notes") else "") +
                           f"Made by SpoolSync - {note} (based on {base}). Change it on SpoolSync's Presets page; edits here get overwritten."],
    })
    p["_base"] = base
    if preset.get("spool_weight_g"):
        p["filament_spool_weight"] = _s(float(preset["spool_weight_g"]))
    nozzle = preset.get("nozzle_temp")
    if nozzle:
        p["nozzle_temperature"] = _s(int(nozzle))
        p["nozzle_temperature_initial_layer"] = _s(int(tuning.get("first_layer_nozzle", nozzle)))
        lo, hi = int(nozzle) - 20, int(nozzle) + 20
        p["nozzle_temperature_range_low"] = _s(lo)
        p["nozzle_temperature_range_high"] = _s(hi)
    bed = preset.get("bed_temp")
    if bed is not None and bed != "":
        first = tuning.get("first_layer_bed", bed)
        for plate in PLATES:
            p[plate] = _s(int(bed))
            p[plate + "_initial_layer"] = _s(int(first))
    for key, (option, _) in TUNING.items():
        if option and key in tuning and key != "first_layer_nozzle":
            p[option] = _s(tuning[key])
    if "pressure_advance" in tuning:
        p["enable_pressure_advance"] = ["1"]
    return p


EMPTY_PRESET = {"name": "Empty", "brand": "Generic", "material": "PLA", "density_g_cm3": 1.24}


def _with_spool_temps(preset: dict, spool: dict | None) -> dict:
    """The preset as one spool sees it: its colour may have its own temps and Orca settings."""
    if not spool:
        return preset
    out = dict(preset)
    for key in ("nozzle_temp", "bed_temp"):
        if spool.get(key) is not None:
            out[key] = spool[key]
    if spool.get("colour_orca"):
        out["orca"] = {**parse_tuning(preset.get("orca")), **spool["colour_orca"]}
    return out


def info_text(base: str) -> str:
    # standalone preset: no parent, so no base_id
    return f"sync_info = create\nuser_id = \nsetting_id = \nbase_id = \nupdated_time = {int(time.time())}\n"


def _int0(v) -> int:
    try:
        return int(float((v or ["0"])[0]))
    except (TypeError, ValueError, IndexError):
        return 0


def share_temp_range(profiles: list[dict]) -> None:
    """Widen every profile's "Recommended nozzle temperature" range to cover every profile's print
    temperature. Orca refuses to slice two filaments together unless each one's nozzle temperature
    is inside the other's range (PLA 220 vs PETG 250 = "Selected nozzle temperatures are
    incompatible"), and the range does nothing else - the print temperatures stay as they are.
    Settings -> OrcaSlicer -> "Let any SpoolSync filaments print together" turns this off."""
    temps = [t for t in (_int0(p.get("nozzle_temperature")) for p in profiles) if t > 0]
    if len(temps) < 2:
        return
    lo, hi = min(temps), max(temps)
    for p in profiles:
        own_lo = _int0(p.get("nozzle_temperature_range_low")) or lo
        own_hi = _int0(p.get("nozzle_temperature_range_high")) or hi
        p["nozzle_temperature_range_low"] = _s(min(own_lo, lo))
        p["nozzle_temperature_range_high"] = _s(max(own_hi, hi))


def build(conn: sqlite3.Connection, mix_temps: bool = True) -> dict:
    """Every SpoolSync profile Orca should have, with a version hash the sync script compares.
    mix_temps: share one recommended nozzle range so any of them slice together (share_temp_range)."""
    presets = {p["id"]: p for p in inventory.list_presets(conn)}
    groups: dict[tuple, dict] = {}
    for s in inventory.list_spools(conn):
        key = (s["preset_id"], (s["colour_hex"] or "").upper(), (s["colour_name"] or "").strip().lower(), s["finish"],
               s.get("colour_style") or "", ",".join(s.get("colours") or []) if s.get("colour_style") else "")
        g = groups.setdefault(key, {"spool": s, "count": 0, "grams": 0.0, "ids": []})
        g["count"] += 1
        g["ids"].append(s["id"])
        g["grams"] += s["remaining_g"] or 0

    profiles = []
    used = set()
    spool_profile: dict[int, str] = {}
    for (pid, hex_, _, finish, _style, _hexes), g in sorted(groups.items(), key=lambda kv: (presets.get(kv[0][0], {}).get("name", ""), kv[0][2])):
        preset = presets.get(pid)
        if preset is None:
            continue
        s = g["spool"]
        colour = s["colour_name"] or "Colour " + (hex_ or "?")
        # "Cherry Red PLA Matte · Sunlu": brand at the end, like everywhere in SpoolSync
        name = _safe(profile_name(colour, preset))
        if name.lower() in used:
            name = _safe(f"{name} {hex_.lstrip('#')}")
        used.add(name.lower())
        note = f"{g['count']} spool(s) in stock"
        profiles.append(profile(name, _with_spool_temps(preset, s), hex_, finish, note))
        for sid in g["ids"]:
            spool_profile[sid] = PREFIX + name

    # No fixed "Loaded spool" / "CFS 1A" profiles any more (owner, 29 Nov): Load AMS puts each
    # slot's own spool profile into the project directly.
    if mix_temps:
        share_temp_range(profiles)

    files = []
    for p in profiles:
        base = p.pop("_base", "")
        files.append({"file": _safe(p["name"]) + ".json", "name": p["name"], "json": p,
                      "info": info_text(base)})
    digest = hashlib.sha1(json.dumps([f["json"] for f in files], sort_keys=True).encode()).hexdigest()[:16]
    return {"version": digest, "prefix": PREFIX, "old_prefixes": list(OLD_PREFIXES), "profiles": files,
            "spool_profile": spool_profile}


def lane_data(conn: sqlite3.Connection, mix_temps: bool = True) -> dict:
    """What Orca's Load AMS button reads (Moonraker `lane_data` namespace): one lane per slot.
    With a CFS connected: lane 0..3 = 1A..1D (more units follow); without one: lane 0 = the spool
    on the external holder. Each lane names the exact SpoolSync profile via its filament_id."""
    built = build(conn, mix_temps)
    by_name = {f["name"]: f["json"] for f in built["profiles"]}
    spool_profile = built["spool_profile"]

    def lane(index: int, spool_id) -> dict:
        entry = {"lane": str(index), "material": "", "color": "", "filament_id": ""}
        spool = inventory.get_spool(conn, spool_id) if spool_id else None
        name = spool_profile.get(spool["id"]) if spool else None
        prof = by_name.get(name) if name else None
        if spool and prof:
            entry.update({
                "material": prof["filament_type"][0],
                "color": (spool["colour_hex"] or "#FFFFFF").upper(),
                "filament_id": prof["filament_id"],
                "name": name,
                "spool_id": spool["id"],
            })
            if prof.get("nozzle_temperature"):
                entry["nozzle_temp"] = int(prof["nozzle_temperature"][0])
            if prof.get("hot_plate_temp"):
                entry["bed_temp"] = int(prof["hot_plate_temp"][0])
        return entry

    lanes = {}
    cfs = {row[0]: row for row in conn.execute(
        "SELECT slot_no, spool_id, present FROM slots WHERE printer_id = 1 AND slot_no BETWEEN 1 AND 16")}
    units = sorted({(n - 1) // 4 + 1 for n, r in cfs.items() if r[1] or r[2]})
    if units:
        for unit in units:
            for n in range((unit - 1) * 4 + 1, unit * 4 + 1):
                row = cfs.get(n)
                lanes[f"lane{n}"] = lane(n - 1, row[1] if row else None)
    else:
        feeding = conn.execute("SELECT spool_id FROM slots WHERE printer_id = 1 AND slot_no = 0").fetchone()
        lanes["lane1"] = lane(0, feeding[0] if feeding else None)
    return lanes
