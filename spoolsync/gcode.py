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


_CHANGES_RE = re.compile(r"^;\s*total filament change\s*[=:]\s*(\d+)", re.MULTILINE | re.IGNORECASE)
_MATRIX_RE = re.compile(r"^;\s*flush_volumes_matrix\s*=\s*(.+)$", re.MULTILINE | re.IGNORECASE)
_DENSITY_RE = re.compile(r"^;\s*filament_density\s*=\s*(.+)$", re.MULTILINE | re.IGNORECASE)
_SETTING_RE = r"^;\s*{}\s*=\s*(\S+)"


def _setting(text: str, key: str) -> str:
    m = re.search(_SETTING_RE.format(key), text, re.MULTILINE | re.IGNORECASE)
    return m.group(1).strip() if m else ""


def _floats(value: str, sep: str) -> list[float]:
    out = []
    for part in value.replace(";", ",").split(","):
        try:
            out.append(float(part.strip().strip('"')))
        except ValueError:
            return []
    return out


def estimate_purge(text: str, grams: list[float] | None) -> list[float]:
    """Grams of each filament the K2 purges at colour changes that the slicer's own totals leave
    out, or [] when there's nothing to add.

    Orca's "filament used [g]" only counts purge that is printed (a prime tower with purge in
    the tower). The K2 purges into its chute by itself at each CFS swap (Jake's profile:
    purge_in_prime_tower = 0), so that waste isn't in the file's totals. The file's end
    summary has the number of changes and its config block the flush volume matrix (mm³,
    already times flush_multiplier) and the densities. Which colour follows which isn't in
    the parts read, so each used filament gets an equal share of the changes, each costing the
    average flush into that filament from the other used ones."""
    if not grams:
        return []
    m = _CHANGES_RE.search(text)
    changes = int(m.group(1)) if m else 0
    if changes <= 0:
        return []
    if _setting(text, "enable_prime_tower") == "1" and _setting(text, "purge_in_prime_tower") == "1":
        return []  # purged into the tower: already in the totals
    n = len(grams)
    m = _MATRIX_RE.search(text)
    matrix = _floats(m.group(1), ",") if m else []
    if len(matrix) < n * n:
        return []
    m = _DENSITY_RE.search(text)
    density = _floats(m.group(1), ";") if m else []
    used = [i for i in range(n) if grams[i] and grams[i] > 0]
    if len(used) < 2:
        return []
    share = changes / len(used)
    out = [0.0] * n
    for to in used:
        flush = [matrix[frm * n + to] for frm in used if frm != to]
        mm3 = sum(flush) / len(flush) if flush else 0.0
        rho = density[to] if to < len(density) and density[to] > 0 else 1.24
        out[to] = round(share * mm3 / 1000.0 * rho, 2)
    return out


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

    # the K2's own purge at colour changes isn't in the slicer's grams: add it (an estimate)
    purge = estimate_purge(text, grams)
    if purge:
        grams = [round(g + p, 2) for g, p in zip(grams, purge)]

    return {"grams": grams, "types": types, "colours": colours, "names": names, "purge_g": purge}
