from __future__ import annotations

"""Phone notifications. Printer events become short messages in an in-memory feed; the phone app
long-polls GET /api/notifications and shows each one as an Android notification.

Kinds (each can be switched off under Settings > Notifications, config section `notify`):
  print_done     print finished          print_failed   print stopped with an error
  print_cancelled  print cancelled       paused         print paused (filament runout, a pause in the gcode...)
  spool_low      a spool went below its low mark
  swap_stuck     the CFS has been loading / unloading for longer than `swap_stuck_min` minutes
  test           Settings > Notifications > Send a test
"""

import itertools
import threading
import time
import uuid
from datetime import datetime, timezone

KINDS = ("print_done", "print_failed", "print_cancelled", "paused", "spool_low", "swap_stuck")
DEFAULTS = {k: True for k in KINDS} | {"print_cancelled": False, "swap_stuck_min": 3}
KEEP = 100


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _duration(started_at: str | None) -> str:
    if not started_at:
        return ""
    try:
        start = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
    except ValueError:
        return ""
    mins = int((datetime.now(timezone.utc) - start).total_seconds() // 60)
    if mins < 1:
        return ""
    return f"{mins // 60} h {mins % 60} min" if mins >= 60 else f"{mins} min"


def _short(filename: str | None) -> str:
    name = (filename or "").rsplit("/", 1)[-1]
    for ext in (".gcode", ".bgcode", ".gco", ".g"):
        if name.lower().endswith(ext):
            return name[: -len(ext)]
    return name or "Print"


class Notifier:
    def __init__(self, bus=None, conn=None, cfg_getter=None):
        self.conn = conn
        self.cfg_getter = cfg_getter or (lambda: {})
        self.boot = uuid.uuid4().hex[:8]
        self.items: list[dict] = []
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self._last_state = None
        self._swap_since = None
        self._swap_sent = False
        if bus is not None:
            bus.subscribe(self.on_event)

    # ---- settings -----------------------------------------------------------------------------
    def settings(self) -> dict:
        out = dict(DEFAULTS)
        out.update({k: v for k, v in (self.cfg_getter().get("notify") or {}).items() if k in DEFAULTS})
        return out

    def wanted(self, kind: str) -> bool:
        return kind == "test" or bool(self.settings().get(kind, False))

    # ---- feed ---------------------------------------------------------------------------------
    def add(self, kind: str, title: str, body: str = "", url: str = "/") -> dict | None:
        if not self.wanted(kind):
            return None
        with self._lock:
            item = {"id": next(self._ids), "at": _now_iso(), "kind": kind, "title": title, "body": body, "url": url}
            self.items.append(item)
            del self.items[:-KEEP]
        return item

    def since(self, after: int, boot: str = "") -> dict:
        """Items newer than `after`. A different `boot` (server restarted) starts over: the phone
        gets only what's new since its last poll, never a replay."""
        with self._lock:
            if boot and boot != self.boot:
                return {"boot": self.boot, "last_id": self.items[-1]["id"] if self.items else 0, "items": []}
            items = [i for i in self.items if i["id"] > after]
            return {"boot": self.boot, "last_id": self.items[-1]["id"] if self.items else 0, "items": items}

    def latest_id(self) -> int:
        with self._lock:
            return self.items[-1]["id"] if self.items else 0

    # ---- events -------------------------------------------------------------------------------
    def on_event(self, name: str, data: dict) -> None:
        if name == "print_finished":
            self._print_finished(data)
        elif name == "spool_low":
            self._spool_low(data)

    def _print_finished(self, data: dict) -> None:
        state = data.get("state")
        file = _short(data.get("filename"))
        started, used = None, ""
        if self.conn is not None and data.get("print_id") is not None:
            try:
                row = self.conn.execute("SELECT started_at FROM prints WHERE id = ?", (data["print_id"],)).fetchone()
                started = row["started_at"] if row else None
                used = self._used_text(data["print_id"])
            except Exception:
                pass
        took = _duration(started)
        if state == "complete":
            body = " · ".join(x for x in (f"took {took}" if took else "", used) if x)
            self.add("print_done", f"Print done: {file}", body or "Finished.", "/")
        elif state == "error":
            self.add("print_failed", f"Print failed: {file}", "The printer stopped with an error." + (f" Ran {took}." if took else ""), "/")
        else:
            self.add("print_cancelled", f"Print cancelled: {file}", (f"Ran {took}." if took else ""), "/history.html")

    def _used_text(self, print_id: int) -> str:
        from . import costs

        rows = self.conn.execute("SELECT spool_id, grams FROM usage WHERE print_id = ?", (print_id,)).fetchall()
        grams = sum(float(r["grams"] or 0) for r in rows)
        if grams <= 0:
            return ""
        book = costs.PriceBook(self.conn, self.cfg_getter())
        priced = [book.cost(r["spool_id"], r["grams"]) for r in rows]
        text = f"used {round(grams)} g"
        if priced and all(c is not None for c in priced):
            text += f" ({costs.currency(self.cfg_getter())}{sum(priced):.2f})"
        return text

    def _spool_low(self, data: dict) -> None:
        label = f"spool #{data.get('spool_id')}"
        if self.conn is not None and data.get("spool_id") is not None:
            try:
                from . import inventory

                sp = inventory.get_spool(self.conn, data["spool_id"])
                if sp:
                    label = f"#{sp['id']} {sp.get('label') or ''}".strip()
            except Exception:
                pass
        left = data.get("remaining_g")
        self.add("spool_low", "Spool running low", f"{label}: {round(float(left or 0))} g left",
                 f"/spools.html#spool-{data.get('spool_id')}")

    # ---- polled every few seconds: things that show up as a state, not an event ---------------
    def tick(self, snap=None, toolhead: dict | None = None, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        state = getattr(snap, "state", None) if snap is not None and getattr(snap, "connected", True) else None
        if state == "paused" and self._last_state == "printing":
            file = _short(getattr(snap, "filename", ""))
            self.add("paused", f"Print paused: {file}", "Check the printer (filament runout or a pause).", "/")
        if state is not None:
            self._last_state = state

        busy = (toolhead or {}).get("state") in ("loading", "unloading", "changing")
        if not busy:
            self._swap_since, self._swap_sent = None, False
            return
        if self._swap_since is None:
            self._swap_since = now
        limit = float(self.settings().get("swap_stuck_min") or 3) * 60
        if not self._swap_sent and now - self._swap_since >= limit:
            self._swap_sent = True
            what = (toolhead or {}).get("state")
            mins = round((now - self._swap_since) / 60)
            self.add("swap_stuck", "CFS swap looks stuck",
                     f"The CFS has been {what} for {mins} min. Check the printer screen.", "/")
