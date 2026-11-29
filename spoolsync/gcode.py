from __future__ import annotations

import re

_GRAMS_PATTERNS = (
    re.compile(r"^;\s*filament used \[g\]\s*=\s*(.+)$", re.MULTILINE | re.IGNORECASE),
    re.compile(r"^;\s*total filament weight \[g\]\s*:\s*(.+)$", re.MULTILINE | re.IGNORECASE),
)
_TYPES_RE = re.compile(r"^;\s*filament_type\s*=\s*(.+)$", re.MULTILINE | re.IGNORECASE)
_NAMES_RE = re.compile(r"^;\s*filament_settings_id\s*=\s*(.+)$", re.MULTILINE | re.IGNORECASE)
_COLOUR_RE = re.compile(r"^;\s*filament_colou?r\s*=\s*(.+)$", re.MULTILINE | re.IGNORECASE)


def _parse_grams(value: str) -> list[float] | None:
    parts = [part.strip() for part in value.split(",")]
    try:
        return [float(part) for part in parts]
    except ValueError:
        return None


def parse_gcode_usage(text: str) -> dict:
    grams = None
    for pattern in _GRAMS_PATTERNS:
        match = pattern.search(text)
        if match:
            grams = _parse_grams(match.group(1))
            break

    types_match = _TYPES_RE.search(text)
    types = [part.strip() for part in types_match.group(1).split(";")] if types_match else []

    colour_match = _COLOUR_RE.search(text)
    colours = [part.strip().upper() for part in colour_match.group(1).split(";")] if colour_match else []

    names_match = _NAMES_RE.search(text)
    names = [part.strip().strip('"').strip() for part in names_match.group(1).split(";")] if names_match else []

    return {"grams": grams, "types": types, "colours": colours, "names": names}
