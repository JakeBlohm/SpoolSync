from __future__ import annotations

from datetime import date
import math
from Crypto.Cipher import AES

FIELDS = [
    ("date", 5),
    ("vendor", 4),
    ("batch", 2),
    ("material", 6),
    ("colour", 7),
    ("length", 4),
    ("serial", 6),
    ("reserved", 14),
]
U_KEY = bytes([113, 51, 98, 117, 94, 116, 49, 110, 113, 102, 90, 40, 112, 102, 36, 49])
D_KEY = bytes([72, 64, 67, 70, 107, 82, 110, 122, 64, 75, 65, 116, 66, 74, 112, 50])
PAYLOAD_KEY = D_KEY
PAYLOAD_KEY_CANDIDATES = {"D_KEY": D_KEY, "U_KEY": U_KEY}
DATA_BLOCKS = (4, 5, 6)
TRAILER_BLOCK = 7
ACCESS_BITS = bytes.fromhex("FF078069")
DEFAULT_KEY = bytes.fromhex("FFFFFFFFFFFF")


def date_code(d: date) -> str:
    return f"{d.month:X}{d.day:02d}{d.year % 100:02d}"


def length_code(grams, density_g_cm3, diameter_mm=1.75) -> str:
    metres = grams / (density_g_cm3 * math.pi * (diameter_mm / 20) ** 2) / 100
    m = int(metres)
    if m < 0:
        m = 0
    elif m > 0xFFFF:
        m = 0xFFFF
    return f"{m:04X}"


def _is_upper_alnum(value: str) -> bool:
    return all(("A" <= c <= "Z") or ("0" <= c <= "9") for c in value)


def build_payload(fields: dict) -> str:
    parts = []
    for name, length in FIELDS:
        if name == "reserved" and name not in fields:
            value = "0" * 14
        else:
            if name not in fields:
                raise ValueError(name)
            value = fields[name]
            if not isinstance(value, str) or len(value) != length or not _is_upper_alnum(value):
                raise ValueError(name)
        parts.append(value)
    return "".join(parts)


def split_fields(text: str) -> dict:
    result = {}
    pos = 0
    for name, length in FIELDS:
        if len(text) - pos < length:
            break
        result[name] = text[pos : pos + length]
        pos += length
    return result


def encrypt_payload(plain: str) -> bytes:
    return AES.new(PAYLOAD_KEY, AES.MODE_ECB).encrypt(plain.encode("ascii"))


def decrypt_payload(data: bytes) -> str:
    return AES.new(PAYLOAD_KEY, AES.MODE_ECB).decrypt(data).decode("ascii")


def decrypt_with_key(data: bytes, key: bytes) -> str | None:
    try:
        return AES.new(key, AES.MODE_ECB).decrypt(data).decode("ascii")
    except Exception:
        return None


def derive_key_a(uid: bytes) -> bytes:
    key = (uid * 16)[:16]
    return AES.new(U_KEY, AES.MODE_ECB).encrypt(key)[:6]


def sector_trailer(uid: bytes) -> bytes:
    k = derive_key_a(uid)
    return k + ACCESS_BITS + k


def payload_for_spool(spool: dict, preset: dict, today: date) -> str:
    from .cfs_codes import effective

    codes = effective(preset, spool.get("finish", ""))
    fields = {
        "date": date_code(today),
        "vendor": codes["vendor_code"],
        "batch": "A2",
        "material": codes["material_code"],
        "colour": "0" + spool["colour_hex"].lstrip("#").upper(),
        "length": length_code(
            spool["remaining_g"],
            preset.get("density_g_cm3", preset.get("density")),
            preset.get("diameter_mm", preset.get("diameter", 1.75)),
        ),
        "serial": f"{spool['id']:06d}",
    }
    return build_payload(fields)
