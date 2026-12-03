from __future__ import annotations

from datetime import datetime

from .box import slot_label
from . import storage
from .slot_matcher import match_slot


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Watcher:
    def __init__(self, adapter, conn, bus, engine, printer_id: int = 1):
        self.adapter = adapter
        self.conn = conn
        self.bus = bus
        self.engine = engine
        self.printer_id = printer_id
        self.last_state = None
        self.last_snapshot = None
        self._last_published_progress = None
        self._gcode_retries = 0

    def _shows_spool(self, reading, spool_id) -> bool:
        from .feed import colour_distance

        row = self.conn.execute("SELECT colour_hex FROM spools WHERE id = ?", (spool_id,)).fetchone()
        return row is not None and colour_distance(row["colour_hex"], reading.colour_hex) < 8

    def tick(self):
        snap = self.adapter.get_snapshot()
        snap.box_meta = getattr(snap, "box_meta", None) or {}
        self.last_snapshot = snap

        if not snap.connected:
            self.last_state = snap.state
            return snap

        changed = False
        for reading in snap.slots:
            row = self.conn.execute(
                "SELECT * FROM slots WHERE printer_id = ? AND slot_no = ?",
                (self.printer_id, reading.slot_no),
            ).fetchone()

            if row is not None and reading.tag_key() == row["tag_seen"]:
                continue

            spool_id = match_slot(self.conn, reading)
            if (
                spool_id is None and row is not None and row["spool_id"] is not None
                and row["present"] and reading.present and not reading.raw_tag
                and len(row["tag_seen"] or "") != 40 and self._shows_spool(reading, row["spool_id"])
            ):
                # Same untagged spool, the printer now shows its colour: SpoolSync's CFS sync wrote
                # the picked spool to the slot. Keep it (this used to lose a spool set by hand or by
                # dragging on the Storage page when the match by type + colour wasn't unique).
                spool_id = row["spool_id"]
            if 1 <= reading.slot_no <= 16:
                # one place per spool: it leaves storage / other slots, the one it replaced swaps out
                storage.settle_cfs(self.conn, reading.slot_no, spool_id)
            self.conn.execute(
                "INSERT INTO slots ("
                "printer_id, slot_no, spool_id, tag_seen, present, material_code, colour_hex, updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(printer_id, slot_no) DO UPDATE SET "
                "spool_id = excluded.spool_id, "
                "tag_seen = excluded.tag_seen, "
                "present = excluded.present, "
                "material_code = excluded.material_code, "
                "colour_hex = excluded.colour_hex, "
                "updated_at = excluded.updated_at",
                (
                    self.printer_id,
                    reading.slot_no,
                    spool_id,
                    reading.tag_key(),
                    reading.present,
                    reading.material_code,
                    reading.colour_hex,
                    _now(),
                ),
            )
            changed = True

            label = getattr(reading, "label", None) or slot_label(reading.slot_no)
            self.bus.publish(
                "slot_changed",
                {"slot_no": reading.slot_no, "label": label, "spool_id": spool_id},
            )

            if (
                self.engine.active is not None
                and reading.slot_no in self.engine.active["plan"]
                and spool_id is not None
            ):
                self.engine.swap(reading.slot_no, spool_id, snap.progress)

        if changed:
            self.conn.commit()

        if (
            self.engine.active is not None
            and not self.engine.active.get("plan")
            and self.engine.active.get("usage_known", 0) == 0
            and self._gcode_retries < 5
        ):
            self._gcode_retries += 1
            rows = self.conn.execute(
                "SELECT slot_no, spool_id FROM slots WHERE printer_id = ?",
                (self.printer_id,),
            ).fetchall()
            slot_spools = {row["slot_no"]: row["spool_id"] for row in rows}
            gcode_text = self.adapter.fetch_gcode(snap.filename)
            self.engine.retry_plan(gcode_text, slot_spools, snap.loaded_slot)

        if self.engine.active is None and snap.filename and snap.state in (
            "printing", "paused", "complete", "cancelled", "error"
        ):
            # SpoolSync restarted (e.g. Update) during this print: carry on tracking it, or charge
            # it if it ended while we were restarting
            ended = snap.state not in ("printing", "paused")
            if self.engine.resume(snap.filename, max_age_s=1800 if ended else None):
                self._last_published_progress = snap.progress
                self._gcode_retries = 0
        if snap.state in ("printing", "paused") and self.engine.active is None:
            rows = self.conn.execute(
                "SELECT slot_no, spool_id FROM slots WHERE printer_id = ?",
                (self.printer_id,),
            ).fetchall()
            slot_spools = {row["slot_no"]: row["spool_id"] for row in rows}
            gcode_text = self.adapter.fetch_gcode(snap.filename)
            self.engine.start(
                snap.filename,
                gcode_text,
                slot_spools,
                snap.progress,
                snap.loaded_slot,
                cfs_connected=len(snap.slots) > 0,
                box_meta=snap.box_meta,
            )
            self._last_published_progress = snap.progress
            self._gcode_retries = 0

        if self.engine.active is not None and snap.state in ("printing", "paused"):
            # Spool swapped on the holder mid-print (no CFS): loaded from the dashboard, the app or
            # the printer's own Load detection - all end up in slot 0. Count it as a swap.
            plan0 = self.engine.active.get("plan", {}).get(0)
            if plan0 is not None:
                row = self.conn.execute(
                    "SELECT spool_id FROM slots WHERE printer_id = ? AND slot_no = 0", (self.printer_id,)
                ).fetchone()
                current = row["spool_id"] if row is not None else None
                segs = plan0.get("segments") or []
                if current is not None and (not segs or segs[-1][0] != current):
                    self.engine.swap(0, current, snap.progress)
                    self.bus.publish("print_spool_swap", {"print_id": self.engine.active["print_id"],
                                                          "spool_id": current, "progress": snap.progress})
            self.engine.update_progress(snap.progress)
            if (
                self._last_published_progress is None
                or abs(snap.progress - self._last_published_progress) >= 0.01
            ):
                self.bus.publish(
                    "print_progress",
                    {
                        "print_id": self.engine.active["print_id"],
                        "progress": snap.progress,
                    },
                )
                self._last_published_progress = snap.progress

        if self.engine.active is not None and snap.state in (
            "complete",
            "cancelled",
            "error",
            "standby",
        ):
            state = "cancelled" if snap.state == "standby" else snap.state
            self.engine.finish(state, snap.progress, getattr(snap, "filament_used_mm", None))
            self._last_published_progress = None
            self._gcode_retries = 0

        self.last_state = snap.state
        self.last_snapshot = snap
        return snap
