"""Filament catalogue for auto-filling spools and presets.

Data: SpoolmanDB (https://github.com/Donkie/SpoolmanDB, MIT licence) - manufacturers' filaments
with colour names + hex codes, finish, density, net/empty spool weight and temperatures.
A compact 1.75 mm snapshot ships in `catalog_data/spoolmandb.json.gz`; `refresh()` rebuilds it
from the latest GitHub source into the data folder.

Row keys (kept short to stay small): m manufacturer, l product line ("High Speed Matte"),
t material, c colour name, h list of hex codes (several = multicolour), d density,
w [[net g, empty spool g|None], ...], e nozzle °C, b bed °C, f finish (matte/glossy),
p pattern (marble/sparkle), tr translucent, g glow, md multicolour direction (c coaxial =
two-tone side by side, l longitudinal = gradient along the spool).
"""
from __future__ import annotations

import gzip
import io
import json
import re
import tarfile
import time
from pathlib import Path

BUNDLED = Path(__file__).resolve().parent / "catalog_data" / "spoolmandb.json.gz"
SOURCE_TARBALL = "https://codeload.github.com/Donkie/SpoolmanDB/tar.gz/refs/heads/main"


def build_rows(manufacturer_files) -> list[dict]:
    """manufacturer_files: iterable of parsed SpoolmanDB `filaments/*.json` documents."""
    rows = []
    for doc in manufacturer_files:
        man = doc["manufacturer"]
        for fil in doc.get("filaments", []):
            if 1.75 not in fil.get("diameters", []):
                continue
            line = " ".join(fil["name"].replace("{color_name}", "").replace(" - ", " ").split()).strip(" -")
            weights = [[w["weight"], w.get("spool_weight")] for w in fil.get("weights", [])]
            et = fil.get("extruder_temp") or (
                sum(fil["extruder_temp_range"]) // 2 if fil.get("extruder_temp_range") else None)
            bt = fil.get("bed_temp") or (
                sum(fil["bed_temp_range"]) // 2 if fil.get("bed_temp_range") else None)
            for c in fil.get("colors", []):
                hexes = c.get("hexes") or ([c["hex"]] if c.get("hex") else [])
                r = {"m": man, "l": line, "t": fil["material"], "c": c["name"], "h": hexes,
                     "d": fil.get("density"), "w": weights}
                if et:
                    r["e"] = et
                if bt:
                    r["b"] = bt
                fin = c.get("finish", fil.get("finish"))
                pat = c.get("pattern", fil.get("pattern"))
                if fin:
                    r["f"] = fin
                if pat:
                    r["p"] = pat
                if c.get("translucent", fil.get("translucent")):
                    r["tr"] = 1
                if c.get("glow", fil.get("glow")):
                    r["g"] = 1
                direction = c.get("multi_color_direction", fil.get("multi_color_direction"))
                if len(hexes) > 1 and direction in ("coaxial", "longitudinal"):
                    r["md"] = "c" if direction == "coaxial" else "l"
                rows.append(r)
    return rows


def _pack(rows: list[dict], note: str) -> bytes:
    data = {"source": "SpoolmanDB (https://github.com/Donkie/SpoolmanDB, MIT licence)",
            "built": note, "rows": rows}
    return gzip.compress(json.dumps(data, separators=(",", ":")).encode(), 9)


class Catalog:
    def __init__(self, data_dir: Path | None = None, bundled: Path = BUNDLED):
        self.data_dir = Path(data_dir) if data_dir else None
        self.bundled = bundled
        self._rows: list[dict] | None = None
        self.info: dict = {}

    @property
    def local_file(self) -> Path | None:
        return self.data_dir / "spoolmandb.json.gz" if self.data_dir else None

    def _load(self) -> list[dict]:
        if self._rows is None:
            path = self.local_file if self.local_file and self.local_file.exists() else self.bundled
            data = json.loads(gzip.decompress(path.read_bytes()))
            self._rows = data["rows"]
            for i, row in enumerate(self._rows):
                row["id"] = i
                row["_k"] = " ".join([row["m"], row["l"], row["t"], row["c"]]).lower()
            self.info = {"source": data.get("source", ""), "built": data.get("built", ""),
                         "count": len(self._rows), "brands": len({r["m"] for r in self._rows}),
                         "file": "downloaded" if path != self.bundled else "bundled"}
        return self._rows

    def status(self) -> dict:
        self._load()
        return dict(self.info)

    def brands(self) -> list[str]:
        return sorted({r["m"] for r in self._load()}, key=str.lower)

    # a typed word also matches these (brands' marketing words / spellings SpoolmanDB uses)
    SYNONYMS = {"rapid": ["high speed"], "hs": ["high speed"], "matt": ["matte"],
                "gray": ["grey"], "grey": ["gray"], "transparent": ["translucent", "clear"],
                "translucent": ["transparent", "clear"], "clear": ["transparent", "translucent"]}

    def search(self, q: str = "", brand: str = "", material: str = "", limit: int = 40) -> list[dict]:
        words = [w for w in re.split(r"\s+", (q or "").lower().strip()) if w]
        options = [[w] + self.SYNONYMS.get(w, []) for w in words]
        brand = (brand or "").lower()
        material = (material or "").lower()
        out = []
        for row in self._load():
            if brand and row["m"].lower() != brand:
                continue
            if material and row["t"].lower() != material:
                continue
            if options and not all(any(o in row["_k"] for o in opts) for opts in options):
                continue
            out.append(row)
        # prefer exact material word hits and shorter names (plain lines before speciality)
        if words:
            out.sort(key=lambda r: (not any(w == r["t"].lower() for w in words), len(r["_k"])))
        return [public(r) for r in out[:limit]]

    def line_rows(self, key: str) -> list[dict]:
        """Every colour of one product line ("Sunlu|High Speed Matte|PETG")."""
        return [public(r) for r in self._load() if line_key(r) == key]

    def lines(self, q: str = "", limit: int = 30) -> list[dict]:
        """Distinct product lines matching the words (for linking a preset)."""
        seen = {}
        for r in self.search(q, limit=100000):
            if r["key"] not in seen:
                seen[r["key"]] = {"key": r["key"], "name": r["preset_name"], "brand": r["brand"],
                                  "material": r["material"], "colours": 0, "hexes": [],
                                  "density": r["density"], "net_weight_g": r["net_weight_g"],
                                  "spool_weight_g": r["spool_weight_g"], "nozzle_temp": r["nozzle_temp"],
                                  "bed_temp": r["bed_temp"], "finish": r["finish"]}
            if len(seen[r["key"]]["hexes"]) < 8 and r["colour_hex"]:
                seen[r["key"]]["hexes"].append(r["colour_hex"])
            seen[r["key"]]["colours"] += 1
        return list(seen.values())[:limit]

    def guess_line(self, name: str, brand: str, material: str) -> str:
        """The one product line a preset name clearly means, or "" if unsure."""
        brand_l, mat_l = (brand or "").lower(), (material or "").lower()
        words = [w for w in re.split(r"\s+", (name or "").lower()) if w and w != brand_l]
        keys = {r["key"] for r in self.search(" ".join(words), brand=brand, limit=100000)
                if r["material"].lower() == mat_l}
        if len(keys) == 1:
            return keys.pop()
        # several lines: an exact name match wins ("Sunlu PETG" -> the plain PETG line)
        exact = [k for k in keys if self._line_name(k).lower() == (name or "").lower()]
        return exact[0] if len(exact) == 1 else ""

    def _line_name(self, key: str) -> str:
        m, l, t = key.split("|")
        return preset_name({"m": m, "l": l, "t": t})

    def get(self, row_id: int) -> dict | None:
        rows = self._load()
        return public(rows[row_id]) if 0 <= row_id < len(rows) else None

    def refresh(self, fetch=None) -> dict:
        """Rebuild from the latest SpoolmanDB source on GitHub (needs internet on the server)."""
        if self.local_file is None:
            raise RuntimeError("no data folder")
        if fetch is None:
            import httpx

            def fetch(url):
                r = httpx.get(url, timeout=60, follow_redirects=True)
                r.raise_for_status()
                return r.content

        raw = fetch(SOURCE_TARBALL)
        docs = []
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
            for member in tar.getmembers():
                parts = member.name.split("/")
                if len(parts) == 3 and parts[1] == "filaments" and parts[2].endswith(".json") and member.isfile():
                    docs.append(json.load(tar.extractfile(member)))
        rows = build_rows(docs)
        if len(rows) < 100:
            raise RuntimeError(f"only {len(rows)} filaments found - keeping the old list")
        self.local_file.parent.mkdir(parents=True, exist_ok=True)
        self.local_file.write_bytes(_pack(rows, time.strftime("%Y-%m-%d")))
        self._rows = None
        return self.status()


def style_of(row: dict) -> str:
    """SpoolSync multi-colour style for a catalogue row: '' / dual / gradient / multi."""
    hexes = row.get("h") or []
    text = (row.get("l", "") + " " + row.get("c", "")).lower()
    if "rainbow" in text or "multicolo" in text:
        return "multi"
    if len(hexes) < 2:
        return ""
    if row.get("md") == "c":
        return "dual"
    if row.get("md") == "l" or "gradient" in text:
        return "gradient"
    return "dual" if len(hexes) == 2 else "gradient"


def finish_of(row: dict) -> str:
    """SpoolSync finish (see inventory.FINISHES) for a catalogue row."""
    if row.get("g"):
        return "glow"
    if row.get("p") in ("marble", "sparkle"):
        return row["p"]
    if row.get("tr"):
        return "transparent"
    text = (row.get("l", "") + " " + row.get("c", "")).lower()
    if "silk" in text:
        return "silk"
    if row.get("f") == "matte" or "matte" in text or "matt " in text + " ":
        return "matte"
    for word, fin in (("metal", "metallic"), ("wood", "wood"), ("carbon", "carbon"), ("-cf", "carbon"),
                      ("marble", "marble"), ("sparkle", "sparkle"), ("glitter", "sparkle"), ("galaxy", "sparkle"),
                      ("glow", "glow"), ("transparent", "transparent"),
                      ("translucent", "transparent"), ("clear", "transparent")):
        if word in text:
            return fin
    return ""


def line_key(row: dict) -> str:
    return f"{row['m']}|{row['l']}|{row['t']}"


def public(row: dict) -> dict:
    weights = row.get("w") or [[1000, None]]
    net, empty = next((w for w in weights if w[0] == 1000), weights[0])
    hexes = ["#" + h.upper() for h in row.get("h") or []]
    return {
        "id": row["id"],
        "brand": row["m"],
        "line": row["l"],
        "material": row["t"],
        "colour_name": row["c"],
        "colour_hex": hexes[0] if hexes else "",
        "colour_hexes": hexes,
        "finish": finish_of(row),
        "colour_style": style_of(row),
        "density": row.get("d"),
        "net_weight_g": net,
        "spool_weight_g": empty,
        "weights": [{"net_g": w[0], "spool_g": w[1]} for w in weights],
        "nozzle_temp": row.get("e"),
        "bed_temp": row.get("b"),
        "preset_name": preset_name(row),
        "key": line_key(row),
    }


def preset_name(row: dict) -> str:
    """'Sunlu' + 'PETG' + 'High Speed Matte' -> 'Sunlu High Speed Matte PETG' (no repeated words)."""
    parts = [row["m"]]
    line = row.get("l", "")
    if line and line.lower() != row["t"].lower():
        parts.append(line)
    if row["t"].lower() not in " ".join(parts).lower().split():
        parts.append(row["t"])
    return " ".join(parts)
