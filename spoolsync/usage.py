from __future__ import annotations

import json
from datetime import datetime

from spoolsync import inventory
from spoolsync.box import slot_label
from spoolsync.gcode import parse_gcode_usage


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def filament_to_slot(index: int, count: int, loaded_slot: int | None = None) -> int:
    if count == 1 and loaded_slot is not None:
        return loaded_slot
    return index + 1


class UsageEngine:
    def __init__(self, conn, bus, printer_id: int = 1, archive_at_g: float = 5.0):
        self.conn = conn
        self.bus = bus
        self.printer_id = printer_id
        self.archive_at_g = archive_at_g
        self.active: dict | None = None

    def start(
        self,
        filename: str,
        gcode_text: str | None,
        slot_spools: dict[int, int | None],
        progress: float = 0.0,
        loaded_slot: int | None = None,
        cfs_connected: bool = True,
        box_meta: dict | None = None,
    ) -> int:
        usage = parse_gcode_usage(gcode_text or "") or {}
        grams = usage.get("grams")
        plan: dict[int, dict] = {}

        if grams is None:
            usage_known = 0
        else:
            usage_known = 1
            if cfs_connected:
                for index, value in enumerate(grams):
                    if value is None or value <= 0:
                        continue
                    slot_no = filament_to_slot(index, len(grams), loaded_slot)
                    plan[slot_no] = {
                        "grams": value,
                        "segments": [[slot_spools.get(slot_no), progress]],
                    }
            else:
                total_grams = sum(
                    value for value in grams if value is not None and value > 0
                )
                if total_grams > 0:
                    plan[0] = {
                        "grams": total_grams,
                        "segments": [[slot_spools.get(0), progress]],
                    }

        with self.conn:
            cursor = self.conn.execute(
                "INSERT INTO prints "
                "(printer_id, filename, state, progress, usage_known, estimated, started_at) "
                "VALUES (?, ?, 'printing', ?, ?, 0, ?)",
                (self.printer_id, filename, progress, usage_known, _now()),
            )
            print_id = cursor.lastrowid
            if box_meta is not None:
                self.conn.execute(
                    "UPDATE prints SET box_meta = ? WHERE id = ?",
                    (json.dumps(box_meta), print_id),
                )

        self.active = {
            "print_id": print_id,
            "filename": filename,
            "plan": plan,
            "start_progress": progress,
            "progress": progress,
            "usage_known": usage_known,
            "types": usage.get("types") or [],
            "colours": usage.get("colours") or [],
        }
        self.bus.publish("print_started", {"print_id": print_id, "filename": filename})
        return print_id

    def retry_plan(
        self,
        gcode_text: str | None,
        slot_spools: dict[int, int | None],
        loaded_slot: int | None = None,
    ) -> bool:
        if self.active is None:
            return False
        if self.active.get("usage_known", 0) != 0:
            return False

        usage = parse_gcode_usage(gcode_text or "") or {}
        grams = usage.get("grams")
        if grams is None:
            return False

        start_progress = self.active.get("start_progress", 0.0)
        plan: dict[int, dict] = {}
        for index, value in enumerate(grams):
            if value is None or value <= 0:
                continue
            slot_no = filament_to_slot(index, len(grams), loaded_slot)
            plan[slot_no] = {
                "grams": value,
                "segments": [[slot_spools.get(slot_no), start_progress]],
            }

        self.active["plan"] = plan
        self.active["usage_known"] = 1
        self.active["types"] = usage.get("types") or []
        self.active["colours"] = usage.get("colours") or []
        with self.conn:
            self.conn.execute(
                "UPDATE prints SET usage_known = 1 WHERE id = ?",
                (self.active["print_id"],),
            )
        return True

    def update_progress(self, p: float) -> None:
        if self.active is None:
            return
        self.active["progress"] = p
        with self.conn:
            self.conn.execute(
                "UPDATE prints SET progress = ? WHERE id = ?",
                (p, self.active["print_id"]),
            )

    def swap(self, slot_no: int, new_spool_id: int | None, p: float) -> None:
        if self.active is None:
            return
        plan = self.active.get("plan", {})
        if slot_no not in plan:
            return
        segments = plan[slot_no].setdefault("segments", [])
        if not segments or segments[-1][0] != new_spool_id:
            segments.append([new_spool_id, p])

    def finish(self, state: str, p: float) -> list[dict]:
        if self.active is None:
            return []

        active = self.active
        plan = active.get("plan", {})
        start_progress = active.get("start_progress", 0.0)
        end_p = 1.0 if state == "complete" else min(max(p, 0.0), 1.0)

        updated: list[dict] = []
        seen: set[int] = set()
        any_multi_segment = any(len(entry.get("segments", [])) > 1 for entry in plan.values())

        for slot_no in sorted(plan):
            entry = plan[slot_no]
            plan_grams = entry.get("grams", 0.0)
            segments = entry.get("segments", [])

            for index, segment in enumerate(segments):
                spool_id = segment[0]
                seg_start = segment[1]
                seg_end = segments[index + 1][1] if index + 1 < len(segments) else end_p
                grams = round(plan_grams * max(0.0, seg_end - seg_start), 2)

                if grams == 0 or spool_id is None:
                    continue

                before = inventory.get_spool(self.conn, spool_id)
                source = (
                    "gcode"
                    if state == "complete" and len(segments) == 1 and start_progress == 0
                    else "partial"
                )
                after = inventory.apply_usage(
                    self.conn,
                    spool_id,
                    grams,
                    source,
                    print_id=active["print_id"],
                    slot_no=slot_no,
                    archive_at_g=self.archive_at_g,
                )

                if before is not None and after is not None:
                    threshold = after.get("low_threshold_g")
                    if threshold is None:
                        threshold = before.get("low_threshold_g")
                    if threshold is None:
                        threshold = 100
                    if (
                        before.get("remaining_g", 0.0) > threshold
                        and after.get("remaining_g", 0.0) <= threshold
                    ):
                        self.bus.publish(
                            "spool_low",
                            {"spool_id": spool_id, "remaining_g": after.get("remaining_g")},
                        )

                if spool_id not in seen:
                    seen.add(spool_id)
                    updated.append(after)

        estimated = 1 if (state != "complete" or any_multi_segment or start_progress > 0) else 0
        with self.conn:
            self.conn.execute(
                "UPDATE prints SET state = ?, progress = ?, estimated = ?, ended_at = ? WHERE id = ?",
                (state, end_p, estimated, _now(), active["print_id"]),
            )

        self.bus.publish(
            "print_finished",
            {"print_id": active["print_id"], "filename": active["filename"], "state": state},
        )
        self.active = None
        return updated

    def status(self) -> dict | None:
        if self.active is None:
            return None

        progress = self.active.get("progress", 0.0)
        needed = []
        for slot_no in sorted(self.active.get("plan", {})):
            entry = self.active["plan"][slot_no]
            needed.append(
                {
                    "slot_no": slot_no,
                    "label": slot_label(slot_no),
                    "grams": round(entry.get("grams", 0.0) * max(0.0, 1.0 - progress), 1),
                }
            )

        return {
            "print_id": self.active["print_id"],
            "filename": self.active["filename"],
            "progress": progress,
            "needed": needed,
            "types": self.active.get("types") or [],
            "colours": self.active.get("colours") or [],
        }
