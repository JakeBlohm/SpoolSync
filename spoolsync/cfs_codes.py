"""Creality CFS material codes.

The 6-character material code on a CFS RFID tag is "1" + Creality's filament_id - a number the
printer looks up in its own built-in material list (type, temperatures, name shown on screen).
A code the printer doesn't know can't be used, so SpoolSync never invents codes: a preset with no
code of its own gets the closest Creality material automatically (Generic PETG for any PETG,
Generic PLA-Silk for silk PLA, ...). Brand and exact colour don't need a code - the colour is its
own field on the tag and SpoolSync's spool number (serial) identifies the exact spool.

The list comes from Creality Print's K2 profiles (CrealityOfficial/CrealityPrint,
resources/profiles/Creality/filament/*@Creality K2 0.4 nozzle.json, "filament_id"), checked
24 Nov 2026. 101001 (Hyper PLA) and 106002 (Hyper PETG) were also confirmed on the owner's K2.
"""
from __future__ import annotations

import re

CREALITY_VENDOR = "0276"
GENERIC_VENDOR = "0000"

# filament_id -> name (as Creality names them)
MATERIALS = {
    "00001": "Generic PLA", "00002": "Generic PLA-Silk", "00003": "Generic PETG", "00004": "Generic ABS",
    "00005": "Generic TPU", "00006": "Generic PLA-CF", "00007": "Generic ASA", "00008": "Generic PA",
    "00010": "Generic BVOH", "00011": "Generic PVA", "00013": "Generic PET-CF", "00014": "Generic PETG-CF",
    "00016": "Generic PAHT-CF", "00019": "Generic PP", "00020": "Generic PET", "00027": "Generic PETG-GF",
    "00040": "Generic PLA-HT-GF", "00041": "Generic ABS-GF", "00042": "Generic ABS-CF",
    "00043": "Generic PET-GF15", "00044": "Generic PC-CF", "00045": "Generic ABS-FR",
    "01001": "Hyper PLA", "01002": "Hyper L-W PLA", "01003": "Hyper Luminous", "01004": "Hyper Stardust",
    "01601": "Soleyin Ultra PLA", "02001": "Hyper PLA-CF", "03001": "Hyper ABS", "04001": "CR-PLA",
    "05001": "CR-Silk", "06001": "CR-PETG", "06002": "Hyper PETG", "06003": "Hyper PETG-CF",
    "06004": "Hyper PETG-GF", "06005": "Soleyin Basic PETG", "07001": "CR-ABS", "08001": "Ender-PLA",
    "09001": "EN-PLA+", "09002": "ENDER FAST PLA", "10001": "HP-TPU", "12003": "Hyper PAHT-CF",
    "14001": "CR-PLA Matte", "15001": "CR-PLA Fluo", "16001": "CR-TPU", "19001": "HP-ASA",
    "29001": "Hyper Marble",
}

# material family -> generic filament_id
_GENERIC = {
    "PLA": "00001", "PETG": "00003", "PCTG": "00003", "ABS": "00004", "TPU": "00005", "PLA-CF": "00006",
    "ASA": "00007", "PA": "00008", "BVOH": "00010", "PVA": "00011", "PET-CF": "00013", "PETG-CF": "00014",
    "PA-CF": "00016", "PAHT-CF": "00016", "PP": "00019", "PET": "00020", "PETG-GF": "00027",
    "PLA-GF": "00040", "ABS-GF": "00041", "ABS-CF": "00042", "PC-CF": "00044",
}


def name_of(code: str) -> str:
    code = str(code or "")
    return MATERIALS.get(code[1:] if len(code) == 6 else code, "")


def _creality_product(name: str) -> str | None:
    """'Creality Hyper PLA' -> '01001' when the preset is one of Creality's own filaments."""
    n = re.sub(r"^creality\s+", "", (name or "").strip(), flags=re.I).lower()
    for fid, label in MATERIALS.items():
        if not label.lower().startswith("generic") and label.lower() == n:
            return fid
    return None


def auto(material: str, finish: str = "", name: str = "", brand: str = "") -> dict:
    """The Creality material a preset maps to when it has no code of its own."""
    from .orca import family

    if (brand or "").strip().lower() == "creality":
        fid = _creality_product(name)
        if fid:
            return {"material_code": "1" + fid, "vendor_code": CREALITY_VENDOR, "name": MATERIALS[fid]}
    fam = family(material)
    text = f"{name} {material}".lower()
    if fam == "PLA" and (finish == "silk" or "silk" in text):
        fid = "00002"
    else:
        fid = _GENERIC.get(fam, "00001")
    return {"material_code": "1" + fid, "vendor_code": GENERIC_VENDOR, "name": MATERIALS[fid]}


def effective(preset: dict, finish: str = "") -> dict:
    """Codes to write on a tag: the preset's own if set, else automatic. Adds 'auto' and 'name'."""
    own_m = (preset.get("cfs_material_code") or "").strip()
    own_v = (preset.get("cfs_vendor_code") or "").strip()
    a = auto(preset.get("material", ""), finish, preset.get("name", ""), preset.get("brand", ""))
    if own_m:
        return {"material_code": own_m, "vendor_code": own_v or a["vendor_code"],
                "name": name_of(own_m) or "own code", "auto": False}
    return {**a, "vendor_code": own_v or a["vendor_code"], "auto": True}
