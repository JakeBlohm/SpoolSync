"""Details read straight from a gcode file's comments, for printers whose file list doesn't
include them (the K2's Moonraker sends no print time, filament or thumbnail).

Reads only the start (header + embedded thumbnails) and the end (Orca's summary and config
block) of the file. Understands OrcaSlicer / PrusaSlicer / Creality Print comments.
"""
from __future__ import annotations

import base64
import re

HEAD_BYTES = 512 * 1024
TAIL_BYTES = 160 * 1024

_TIME_PATTERNS = (
    re.compile(r"total estimated time\s*[:=]\s*([^;\n]+)", re.I),
    re.compile(r"^;\s*estimated printing time \(normal mode\)\s*=\s*(.+)$", re.M | re.I),
    re.compile(r"model printing time\s*[:=]\s*([^;\n]+)", re.I),
    re.compile(r"^;\s*TIME\s*:\s*(\d+)\s*$", re.M),
)
_WEIGHT_TOTAL = re.compile(r"^;\s*total filament weight \[g\]\s*[:=]\s*([\d.]+)", re.M | re.I)
_WEIGHT_LIST = re.compile(r"^;\s*filament used \[g\]\s*=\s*(.+)$", re.M | re.I)
_LENGTH_TOTAL = re.compile(r"^;\s*total filament length \[mm\]\s*[:=]\s*([\d.]+)", re.M | re.I)
_TYPES = re.compile(r"^;\s*filament_type\s*=\s*(.+)$", re.M | re.I)
_COLOURS = re.compile(r"^;\s*filament_colou?r\s*=\s*(.+)$", re.M | re.I)
_LAYER_H = re.compile(r"^;\s*layer_height\s*=\s*([\d.]+)", re.M | re.I)
_LAYERS = re.compile(r"^;\s*total layer(?:s| number)\s*[:=]\s*(\d+)", re.M | re.I)
_NAMES = re.compile(r"^;\s*filament_settings_id\s*=\s*(.+)$", re.M | re.I)
_PRINTER = re.compile(r"^;\s*printer_settings_id\s*=\s*(.+)$", re.M | re.I)
_THUMB = re.compile(r"^;\s*thumbnail(?:_(\w+))?\s+begin\s+(\d+)x(\d+)\s+\d+\s*$(.*?)^;\s*thumbnail(?:_\w+)?\s+end",
                    re.M | re.S | re.I)


def parse_duration(text: str) -> int | None:
    """'1d 2h 3m 4s' / '2h 05m' / '7384' -> seconds."""
    text = (text or "").strip()
    if text.isdigit():
        return int(text)
    total, found = 0, False
    for value, unit in re.findall(r"(\d+(?:\.\d+)?)\s*([dhms])", text.lower()):
        total += float(value) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[unit]
        found = True
    return int(total) if found else None


def parse(head: str, tail: str) -> dict:
    text = head + "\n" + tail
    out: dict = {}
    for pat in _TIME_PATTERNS:
        m = pat.search(text)
        if m and (secs := parse_duration(m.group(1))):
            out["estimated_time"] = secs
            break
    m = _WEIGHT_TOTAL.search(text)
    grams = None
    if m:
        grams = float(m.group(1))
    m = _WEIGHT_LIST.search(text)
    if m:
        try:
            per = [float(x) for x in m.group(1).split(",") if x.strip()]
            out["filament_grams"] = per
            if grams is None:
                grams = sum(per)
        except ValueError:
            pass
    if grams:
        out["filament_weight"] = round(grams, 2)
    m = _LENGTH_TOTAL.search(text)
    if m:
        out["filament_length_m"] = round(float(m.group(1)) / 1000, 2)
    m = _TYPES.search(text)
    if m:
        out["filament_types"] = [t.strip() for t in m.group(1).split(";")]
    m = _COLOURS.search(text)
    if m:
        out["filament_colours"] = [c.strip().upper() for c in m.group(1).split(";")]
    m = _NAMES.search(text)
    if m:
        out["filament_names"] = [n.strip().strip('"').strip() for n in m.group(1).split(";")]
    # only the filaments the print really uses (Orca lists every project filament)
    used = out.get("filament_grams")
    if used and len(used) == len(out.get("filament_colours") or []):
        idx = [i for i, g in enumerate(used) if g > 0]
        out["used_colours"] = [out["filament_colours"][i] for i in idx]
        if len(out.get("filament_types") or []) == len(used):
            out["used_types"] = [out["filament_types"][i] for i in idx]
        if len(out.get("filament_names") or []) == len(used):
            out["used_names"] = [out["filament_names"][i] for i in idx]
    m = _LAYER_H.search(text)
    if m:
        out["layer_height"] = float(m.group(1))
    m = _LAYERS.search(text)
    if m:
        out["layers"] = int(m.group(1))
    m = _PRINTER.search(text)
    if m:
        out["printer"] = m.group(1).strip().strip('"')
    return out


def thumbnail(head: str) -> bytes | None:
    """The biggest PNG (or JPG) thumbnail embedded in the header, if any."""
    best, best_px = None, 0
    for fmt, w, h, body in _THUMB.findall(head):
        if fmt and fmt.upper() not in ("PNG", "JPG", "JPEG"):
            continue  # QOI etc.: browsers can't show it
        data = "".join(line.lstrip("; ").strip() for line in body.splitlines())
        try:
            raw = base64.b64decode(data, validate=False)
        except ValueError:
            continue
        if raw[:8] != b"\x89PNG\r\n\x1a\n" and raw[:3] != b"\xff\xd8\xff":
            continue
        px = int(w) * int(h)
        if px > best_px:
            best, best_px = raw, px
    return best
