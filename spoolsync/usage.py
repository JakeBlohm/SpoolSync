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


SAME_COLOUR = 40.0   # RGB distance: "that's this colour" when matching a slice to the CFS


def map_filaments(conn, count: int, types=None, colours=None, loaded_slot: int | None = None,
                  names=None) -> dict:
    """Which CFS slot each filament of a slice prints from. The slice's own filament order
    doesn't say where a colour is in the CFS, so (like the K2's own auto-map) each filament goes
    to the CFS slot holding the same spool: the same SpoolSync profile name ("SS - ..."), else
    the same material family and colour. Each slot is used once where possible. A filament with
    no match goes to slot n if that's free, else the nearest spool. Never a slot of a CFS unit
    that isn't there. Returns {filament index: slot_no}."""
    if count == 1 and loaded_slot is not None:
        return {0: loaded_slot}
    rows = conn.execute(
        "SELECT slot_no, spool_id FROM slots WHERE printer_id = ? AND slot_no BETWEEN 1 AND 16"
        " AND spool_id IS NOT NULL", (1,)).fetchall()
    filled = {}
    for slot_no, spool_id in rows:
        sp = inventory.get_spool(conn, spool_id)
        if sp is not None:
            filled[int(slot_no)] = sp
    if not filled:
        return {i: i + 1 for i in range(count)}
    return assign_slots(count, types, colours, names, filled, _profile_names(conn, filled))


def assign_slots(count: int, types, colours, names, filled: dict, profile_of: dict) -> dict:
    """The matching behind map_filaments. `filled` = {slot_no: {"material", "colour_hex"}} -
    SpoolSync's spools, or what the printer reports in each slot."""
    from .feed import colour_distance
    from .orca import family

    if not filled:
        return {i: i + 1 for i in range(count)}
    types, colours, names = list(types or []), list(colours or []), list(names or [])

    def want(i):
        return (types[i] if i < len(types) else "", colours[i] if i < len(colours) else "",
                (names[i] if i < len(names) else "").strip().lower())

    # every (filament, slot) that's a real match, best first: same profile name, then colour
    pairs = []
    for i in range(count):
        w_type, w_colour, w_name = want(i)
        for n, sp in filled.items():
            same_name = bool(w_name) and (profile_of.get(n) or "").lower() == w_name
            same_family = not w_type or not sp.get("material") or family(w_type) == family(sp["material"])
            dist = colour_distance(w_colour, sp.get("colour_hex") or "") if w_colour else 999.0
            if same_name:
                pairs.append(((0, dist, n != i + 1, n), i, n))
            elif same_family and dist <= SAME_COLOUR:
                pairs.append(((1, dist, n != i + 1, n), i, n))
    pairs.sort()
    out: dict[int, int] = {}
    used: set[int] = set()
    for _key, i, n in pairs:            # one slot per filament where the CFS allows it
        if i not in out and n not in used:
            out[i], used = n, used | {n}
    for _key, i, n in pairs:            # two filaments of the same colour: they share the slot
        if i not in out:
            out[i] = n
    for i in range(count):
        if i in out:
            continue
        if i + 1 in filled and i + 1 not in used:
            out[i] = i + 1
            used.add(i + 1)
            continue
        w_type, w_colour, _ = want(i)
        free = [dict(sp, _slot=n) for n, sp in filled.items() if n not in used] or \
            [dict(sp, _slot=n) for n, sp in filled.items()]
        best = best_spool(free, w_type, w_colour)
        out[i] = best["_slot"] if best else i + 1
        used.add(out[i])
    return out


# The slots the owner confirmed before starting a print from SpoolSync's Files tab
# ({filename: (when, {filament index: slot_no})}); the print's plan uses them instead of guessing.
_PLANNED: dict[str, tuple[float, dict[int, int]]] = {}
PLANNED_MAX_AGE_S = 30 * 60


def plan_mapping(filename: str, slots: dict[int, int]) -> None:
    import time

    _PLANNED[str(filename).strip("/")] = (time.time(), {int(k): int(v) for k, v in slots.items() if v})


def planned_mapping(filename: str, count: int) -> dict[int, int] | None:
    import time

    found = _PLANNED.get(str(filename or "").strip("/"))
    if not found or time.time() - found[0] > PLANNED_MAX_AGE_S:
        return None
    slots = found[1]
    if not slots or max(slots) >= count:
        return None
    return slots


def _profile_names(conn, filled: dict) -> dict[int, str]:
    """slot_no -> the Orca profile name ("SS - White PLA · Sunlu") of the spool in it."""
    try:
        from .orca import build
        spool_profile = build(conn).get("spool_profile") or {}
    except Exception:
        return {}
    return {n: spool_profile.get(sp["id"], "") for n, sp in filled.items()}


def best_spool(spools: list[dict], material: str, colour: str, max_distance: float | None = None):
    """The spool that best fits one filament of a slice: same material family first, then the
    closest colour. `max_distance` (RGB distance) rejects poor colour matches."""
    from .feed import colour_distance
    from .orca import family

    best, best_key = None, None
    for sp in spools:
        if sp is None:
            continue
        same = not material or not sp.get("material") or family(material) == family(sp.get("material"))
        dist = colour_distance(colour, sp.get("colour_hex") or "") if colour else 0.0
        if max_distance is not None and (not same or dist > max_distance):
            continue
        key = (0 if same else 1, dist)
        if best_key is None or key < best_key:
            best, best_key = sp, key
    return best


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
        # SpoolSync was restarted mid-print by a version that didn't save its state: this print's
        # row is still open - adopt it and count the print from the start, not from now
        adopt = self.conn.execute(
            "SELECT id FROM prints WHERE printer_id = ? AND filename = ? AND ended_at IS NULL"
            " AND engine_state IS NULL AND state IN ('printing', 'paused')"
            " AND started_at >= datetime('now', 'localtime', '-2 days') ORDER BY id DESC LIMIT 1",
            (self.printer_id, filename),
        ).fetchone()
        if adopt is not None:
            progress = 0.0

        usage = parse_gcode_usage(gcode_text or "") or {}
        grams = usage.get("grams")
        plan: dict[int, dict] = {}

        if grams is None:
            usage_known = 0
        else:
            usage_known = 1
            if cfs_connected:
                slots_for = {**map_filaments(self.conn, len(grams), usage.get("types"), usage.get("colours"),
                                             loaded_slot, usage.get("names")),
                             **(planned_mapping(filename, len(grams)) or {})}
                for index, value in enumerate(grams):
                    if value is None or value <= 0:
                        continue
                    slot_no = slots_for.get(index, index + 1)
                    if slot_no in plan:  # two filaments from the same slot
                        plan[slot_no]["grams"] += value
                        continue
                    plan[slot_no] = {
                        "grams": value,
                        "segments": [[slot_spools.get(slot_no), progress]],
                        "colour": (usage.get("colours") or [])[index] if index < len(usage.get("colours") or []) else "",
                        "type": (usage.get("types") or [])[index] if index < len(usage.get("types") or []) else "",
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
                    used = [i for i, v in enumerate(grams) if v is not None and v > 0]
                    if len(used) > 1:
                        # manual swaps: each filament is charged to the spool that fits it
                        types, colours = usage.get("types") or [], usage.get("colours") or []
                        plan[0]["filaments"] = [
                            {"grams": grams[i], "type": types[i] if i < len(types) else "",
                             "colour": colours[i] if i < len(colours) else ""} for i in used]

        with self.conn:
            if adopt is not None:
                print_id = adopt[0]
                self.conn.execute("UPDATE prints SET usage_known = ? WHERE id = ?", (usage_known, print_id))
            else:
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
            "purge_g": usage.get("purge_g") or [],
        }
        self._save()
        self.bus.publish("print_started", {"print_id": print_id, "filename": filename})
        return print_id

    # ---- survive a restart (Update during a print) -------------------------------------------
    def _save(self) -> None:
        """Keep the running print's state in the database (prints.engine_state)."""
        if self.active is None:
            return
        state = dict(self.active)
        state["plan"] = {str(k): v for k, v in (self.active.get("plan") or {}).items()}
        import time as _t
        state["saved_at"] = _t.time()
        with self.conn:
            self.conn.execute("UPDATE prints SET engine_state = ? WHERE id = ?",
                              (json.dumps(state), self.active["print_id"]))

    def resume(self, filename: str, max_age_s: float | None = None) -> bool:
        """After a restart: pick up the open print of this file where it was (same spools,
        same plan, swaps so far). True if there was one."""
        if self.active is not None or not filename:
            return self.active is not None
        row = self.conn.execute(
            "SELECT id, engine_state FROM prints WHERE printer_id = ? AND filename = ? AND ended_at IS NULL"
            " AND engine_state IS NOT NULL ORDER BY id DESC LIMIT 1",
            (self.printer_id, filename),
        ).fetchone()
        if row is None:
            return False
        try:
            state = json.loads(row[1])
            state["plan"] = {int(k): v for k, v in (state.get("plan") or {}).items()}
        except (TypeError, ValueError):
            return False
        import time as _t
        if max_age_s is not None and _t.time() - float(state.get("saved_at") or 0) > max_age_s:
            return False  # an old leftover (e.g. a crash long ago) - don't charge it now
        state["print_id"] = row[0]
        self.active = state
        return True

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
        slots_for = {**map_filaments(self.conn, len(grams), usage.get("types"), usage.get("colours"), loaded_slot,
                                     usage.get("names")),
                     **(planned_mapping(self.active.get("filename"), len(grams)) or {})}
        for index, value in enumerate(grams):
            if value is None or value <= 0:
                continue
            slot_no = slots_for.get(index, index + 1)
            if slot_no in plan:
                plan[slot_no]["grams"] += value
                continue
            plan[slot_no] = {
                "grams": value,
                "segments": [[slot_spools.get(slot_no), start_progress]],
                "colour": (usage.get("colours") or [])[index] if index < len(usage.get("colours") or []) else "",
                "type": (usage.get("types") or [])[index] if index < len(usage.get("types") or []) else "",
            }

        self.active["plan"] = plan
        self.active["usage_known"] = 1
        self.active["types"] = usage.get("types") or []
        self.active["purge_g"] = usage.get("purge_g") or []
        self.active["colours"] = usage.get("colours") or []
        with self.conn:
            self.conn.execute(
                "UPDATE prints SET usage_known = 1 WHERE id = ?",
                (self.active["print_id"],),
            )
        self._save()
        return True

    def update_progress(self, p: float) -> None:
        if self.active is None:
            return
        changed = abs(p - (self.active.get("saved_progress") or 0.0)) >= 0.005
        self.active["progress"] = p
        with self.conn:
            self.conn.execute(
                "UPDATE prints SET progress = ? WHERE id = ?",
                (p, self.active["print_id"]),
            )
        if changed:  # every 0.5 %: plenty for a resume, without a write every poll
            self.active["saved_progress"] = p
            self._save()

    def swap(self, slot_no: int, new_spool_id: int | None, p: float) -> None:
        if self.active is None:
            return
        plan = self.active.get("plan", {})
        if slot_no not in plan:
            return
        segments = plan[slot_no].setdefault("segments", [])
        if not segments or segments[-1][0] != new_spool_id:
            segments.append([new_spool_id, p])
            self._save()

    def finish(self, state: str, p: float, printer_used_mm: float | None = None) -> list[dict]:
        if self.active is None:
            return []
        self._note_printer_used(printer_used_mm, state, p)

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
            if entry.get("filaments"):
                self._charge_filaments(entry, slot_no, state, end_p - start_progress, active, updated, seen)
                continue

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

        estimated = 1 if (state != "complete" or any_multi_segment or start_progress > 0
                          or active.get("force_estimated")) else 0
        with self.conn:
            self.conn.execute(
                "UPDATE prints SET state = ?, progress = ?, estimated = ?, ended_at = ?, engine_state = NULL"
                " WHERE id = ?",
                (state, end_p, estimated, _now(), active["print_id"]),
            )

        self.bus.publish(
            "print_finished",
            {"print_id": active["print_id"], "filename": active["filename"], "state": state},
        )
        self.active = None
        return updated

    def _charge_filaments(self, entry, slot_no, state, fraction, active, updated, seen) -> None:
        """Several filaments through one holder (manual swaps, no CFS): charge each filament's
        grams to the spool that fits it. Spools loaded during the print (swaps told to SpoolSync)
        come first; a filament none of them fits goes to a clearly matching spool in stock;
        otherwise it isn't charged (the print is marked estimated)."""
        fraction = 1.0 if state == "complete" and fraction >= 0.999 else max(0.0, min(1.0, fraction))
        loaded = []
        for spool_id, _p in entry.get("segments", []):
            if spool_id is not None and spool_id not in [s["id"] for s in loaded]:
                sp = inventory.get_spool(self.conn, spool_id)
                if sp:
                    loaded.append(sp)
        stock = [s for s in inventory.list_spools(self.conn) if s.get("id") not in [x["id"] for x in loaded]]
        missed = 0
        for fil in entry["filaments"]:
            sp = best_spool(loaded, fil["type"], fil["colour"], max_distance=90) if len(loaded) > 1 else None
            if sp is None and len(loaded) == 1:
                sp = best_spool(loaded, fil["type"], fil["colour"], max_distance=90)
            if sp is None:
                sp = best_spool(stock, fil["type"], fil["colour"], max_distance=40)
            grams = round(fil["grams"] * fraction, 2)
            if sp is None or grams <= 0:
                missed += 1 if grams > 0 else 0
                continue
            after = inventory.apply_usage(self.conn, sp["id"], grams,
                                          "gcode" if fraction == 1.0 else "partial",
                                          print_id=active["print_id"], slot_no=slot_no,
                                          archive_at_g=self.archive_at_g)
            if sp["id"] not in seen and after is not None:
                seen.add(sp["id"])
                updated.append(after)
        if missed:
            active["force_estimated"] = True

    # ---- "Confirm spools" for multi-colour prints --------------------------------------------
    def spool_choices(self) -> dict | None:
        """The running print's colours and which spool each is charged to (CFS prints with more
        than one colour). None when there's nothing to confirm."""
        if self.active is None:
            return None
        plan = self.active.get("plan") or {}
        slots = [n for n in sorted(plan) if n != 0 and not plan[n].get("filaments")]
        if len(slots) < 2:
            return None
        rows = []
        for n in slots:
            e = plan[n]
            segs = e.get("segments") or [[None, 0.0]]
            rows.append({"slot_no": n, "label": slot_label(n), "colour": e.get("colour") or "",
                         "type": e.get("type") or "", "grams": round(e.get("grams") or 0.0, 1),
                         "spool_id": segs[-1][0]})
        return {"print_id": self.active["print_id"], "filename": self.active["filename"],
                "confirmed": bool(self.active.get("spools_confirmed")), "filaments": rows}

    def confirm_spools(self, choice: dict[int, int | None]) -> None:
        """Charge each slot's colour to the chosen spool (from the start of the print, unless the
        spool there was already swapped during it)."""
        if self.active is None:
            return
        plan = self.active.get("plan") or {}
        for n, spool_id in choice.items():
            e = plan.get(n)
            if e is None:
                continue
            segs = e.setdefault("segments", [])
            if len(segs) <= 1:
                e["segments"] = [[spool_id, segs[0][1] if segs else self.active.get("start_progress", 0.0)]]
            elif segs[-1][0] != spool_id:
                segs.append([spool_id, self.active.get("progress", 0.0)])
        self.active["spools_confirmed"] = True
        self._save()

    def _note_printer_used(self, used_mm: float | None, state: str, p: float) -> None:
        """Keep what the printer itself measured (Klipper print_stats.filament_used: everything
        the gcode extruded, all colours together) next to what SpoolSync charged, so the two can
        be compared in History - and the purge estimate checked against a real print."""
        active = self.active or {}
        plan = active.get("plan") or {}
        start = active.get("start_progress", 0.0)
        end_p = 1.0 if state == "complete" else min(max(p, 0.0), 1.0)
        charged = sum((e.get("grams") or 0.0) for e in plan.values()) * max(0.0, end_p - start)
        purge = sum(active.get("purge_g") or []) * max(0.0, end_p - start)
        try:
            row = self.conn.execute("SELECT box_meta FROM prints WHERE id = ?", (active.get("print_id"),)).fetchone()
            if row is None:
                return
            meta = json.loads(row["box_meta"] or "{}") if row["box_meta"] else {}
            meta["charged_g"] = round(charged, 1)
            meta["purge_g"] = round(purge, 1)
            if used_mm and used_mm > 0 and start == 0:
                meta["printer_used_mm"] = round(float(used_mm), 1)
            with self.conn:
                self.conn.execute("UPDATE prints SET box_meta = ? WHERE id = ?", (json.dumps(meta), active["print_id"]))
        except Exception:
            pass

    def live_usage(self) -> dict[int, float]:
        """Grams each spool has used so far in the running print ({spool_id: g}), from the plan
        and the progress - what finish() will charge if the print stopped now. Shown live on the
        Dashboard; the spool itself is only charged at the end."""
        if self.active is None:
            return {}
        plan = self.active.get("plan") or {}
        now = min(max(self.active.get("progress", 0.0), 0.0), 1.0)
        out: dict[int, float] = {}
        for entry in plan.values():
            if entry.get("filaments"):
                continue  # hand swaps on one holder: charged per filament at the end
            grams = entry.get("grams") or 0.0
            segs = entry.get("segments") or []
            for i, (spool_id, start) in enumerate(segs):
                end = segs[i + 1][1] if i + 1 < len(segs) else now
                if spool_id is None:
                    continue
                g = grams * max(0.0, min(end, now) - start)
                if g > 0:
                    out[spool_id] = out.get(spool_id, 0.0) + g
        return {k: round(v, 1) for k, v in out.items()}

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
