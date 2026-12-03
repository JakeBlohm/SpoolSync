from __future__ import annotations

"""What prints cost. Price per kg comes from the spool's colour settings (Presets > colour >
Orca settings > Cost per kg), else its preset's Orca settings, else Settings > Spools > Default
cost per kg. Worked out when asked, so a changed price also re-prices old prints."""

import sqlite3

from . import inventory


def _price(value) -> float | None:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def default_price(cfg: dict) -> float | None:
    return _price((cfg.get("spools") or {}).get("default_cost_per_kg"))


def currency(cfg: dict) -> str:
    return str((cfg.get("spools") or {}).get("currency") or "£")[:4]


class PriceBook:
    """Price per kg by spool id, cached for one request."""

    def __init__(self, conn: sqlite3.Connection, cfg: dict):
        self.conn = conn
        self.default = default_price(cfg)
        self._spools: dict[int, float | None] = {}
        self._presets: dict[int, float | None] = {}
        self._colours: dict[int, dict] = {}

    def _preset_price(self, preset_id: int) -> float | None:
        if preset_id not in self._presets:
            p = inventory.get_preset(self.conn, preset_id) or {}
            self._presets[preset_id] = _price((p.get("orca") or {}).get("cost_per_kg"))
        return self._presets[preset_id]

    def _colour_prices(self, preset_id: int) -> dict:
        if preset_id not in self._colours:
            self._colours[preset_id] = {
                (c["colour_hex"], (c.get("colour_name") or "").lower()): _price((c.get("orca") or {}).get("cost_per_kg"))
                for c in inventory.colour_temps(self.conn, preset_id)
            }
        return self._colours[preset_id]

    def per_kg(self, spool_id) -> float | None:
        if spool_id is None:
            return self.default
        if spool_id not in self._spools:
            spool = inventory.get_spool(self.conn, spool_id)
            price = None
            if spool:
                key = inventory.colour_key(spool.get("colour_hex"), spool.get("colour_name"))
                price = self._colour_prices(spool["preset_id"]).get(key) or self._preset_price(spool["preset_id"])
            self._spools[spool_id] = price or self.default
        return self._spools[spool_id]

    def cost(self, spool_id, grams) -> float | None:
        per_kg = self.per_kg(spool_id)
        try:
            g = float(grams)
        except (TypeError, ValueError):
            return None
        return None if per_kg is None else per_kg * g / 1000.0


def add_costs(conn: sqlite3.Connection, cfg: dict, prints: list[dict]) -> list[dict]:
    """Adds `cost` to each usage entry and `cost` + `cost_complete` to each print."""
    book = PriceBook(conn, cfg)
    for p in prints:
        total, complete = 0.0, True
        for u in p.get("usage") or []:
            c = book.cost(u.get("spool_id"), u.get("grams"))
            u["cost"] = None if c is None else round(c, 2)
            if c is None:
                complete = False
            else:
                total += c
        p["cost"] = round(total, 2) if (p.get("usage") and (complete or total)) else None
        p["cost_complete"] = complete
    return prints


def monthly(conn: sqlite3.Connection, cfg: dict, months: int = 12) -> dict:
    """Grams and cost per calendar month (UTC, by when the usage was charged), newest first.
    Manual corrections (weigh-ins) count too, so the totals match what left the spools."""
    months = max(1, min(int(months), 120))
    book = PriceBook(conn, cfg)
    rows = conn.execute(
        "SELECT spool_id, grams, source, print_id, substr(created_at, 1, 7) AS month FROM usage "
        "WHERE grams > 0 ORDER BY created_at DESC"
    ).fetchall()
    out: dict[str, dict] = {}
    for r in rows:
        m = r["month"]
        if m not in out:
            if len(out) >= months:
                break
            out[m] = {"month": m, "grams": 0.0, "cost": 0.0, "unpriced_g": 0.0, "prints": set()}
        e = out[m]
        e["grams"] += r["grams"]
        c = book.cost(r["spool_id"], r["grams"])
        if c is None:
            e["unpriced_g"] += r["grams"]
        else:
            e["cost"] += c
        if r["print_id"] is not None:
            e["prints"].add(r["print_id"])
    result = [{"month": e["month"], "grams": round(e["grams"], 1), "cost": round(e["cost"], 2),
               "unpriced_g": round(e["unpriced_g"], 1), "prints": len(e["prints"])} for e in out.values()]
    return {"currency": currency(cfg), "months": result}
