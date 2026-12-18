"""Follows the K2's own filament Load / Unload (pressed on the printer's screen) and keeps
SpoolSync's "feeding" spool in step.

From a capture on the owner's K2 (20 Nov 2026), Creality link `feedState`:
- Unload: 11 (heat) -> 12 -> 13 -> 14 -> 0                       (~22 s)
- Load:   1 (heat) -> 2 (feed + purge) -> 3 -> 0                 (~77 s)
- A load that didn't take (old filament still in) went 2 -> 3 -> 0 in 1.4 s, so a load only
  counts when the printer spent at least MIN_FEED_S in state 2.
The external holder's material (boxsInfo) changing on the printer's screen is also watched:
picking "white PLA" there should select the matching stored spool.
"""
from __future__ import annotations

import time
from datetime import datetime

from spoolsync import inventory, storage
from spoolsync.creality_link import cfs_materials, creality_type, external_material, selected_slot, material_payload

MIN_FEED_S = 10.0          # seconds in state 2 for a load to count
PENDING_S = 15 * 60        # "Ready to load" gives up after this
COLOUR_TOLERANCE = 60.0    # RGB distance for "same colour"
CFS_RETRY_S = 5 * 60       # don't re-send the same CFS slot write more often than this
PURGE_MAX_S = 300.0        # a purge (new slot named, gcode not moving yet) shows for at most this
PURGE_GUESS_S = 45.0       # ... or this long when Moonraker's file position isn't known
SWAP_S = 90.0              # a CFS swap with no slot named counts as loading for at most this


class FeedStateMachine:
    """Pure state machine over feedState samples. update() returns an event name or None:
    load_started, load_done, load_failed, unload_started, unload_done, unload_failed."""

    LOAD = {1, 2, 3}
    UNLOAD = {11, 12, 13, 14}

    def __init__(self):
        self.phase: str | None = None
        self.started = 0.0
        self.feed_since: float | None = None
        self.progress = False

    def update(self, state, now: float) -> str | None:
        try:
            state = int(state)
        except (TypeError, ValueError):
            return None
        if state in self.LOAD:
            event = None
            if self.phase != "load":
                self.phase, self.started, self.feed_since = "load", now, None
                event = "load_started"
            if state >= 2 and self.feed_since is None:
                self.feed_since = now
            return event
        if state in self.UNLOAD:
            event = None
            if self.phase != "unload":
                self.phase, self.started, self.progress = "unload", now, False
                event = "unload_started"
            if state >= 12:
                self.progress = True
            return event
        if state == 0 and self.phase is not None:
            phase, self.phase = self.phase, None
            if phase == "load":
                fed = self.feed_since is not None and now - self.feed_since >= MIN_FEED_S
                return "load_done" if fed else "load_failed"
            return "unload_done" if (self.progress or now - self.started >= 8) else "unload_failed"
        return None


def _rgb(hex_colour: str):
    text = str(hex_colour or "").lstrip("#")
    if len(text) != 6:
        return None
    try:
        return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return None


def colour_distance(a: str, b: str) -> float:
    ra, rb = _rgb(a), _rgb(b)
    if ra is None or rb is None:
        return 999.0
    return sum((x - y) ** 2 for x, y in zip(ra, rb)) ** 0.5


def match_spools(conn, external: dict | None) -> list[dict]:
    """Stored spools that fit what the printer says is on the external holder: same material
    family (PLA+ counts as PLA, as the printer sees it), closest colour first. Spools in
    print-from locations first."""
    if not external or not external.get("type"):
        return []
    want = creality_type(external["type"])
    colour = external.get("colour_hex") or ""
    found = []
    for spool in inventory.list_spools(conn):
        if spool.get("archived") or creality_type(spool.get("material") or "") != want:
            continue
        place = storage.place_of(conn, spool["id"])
        dist = colour_distance(spool.get("colour_hex") or "", colour)
        found.append((dist, 0 if _printable(conn, place) else 1, spool))
    found.sort(key=lambda t: (t[0], t[1]))
    return [dict(s, colour_distance=round(d, 1)) for d, _, s in found]


def _printable(conn, place: dict) -> bool:
    if not place or place.get("kind") != "storage" or not place.get("slot_id"):
        return False
    row = conn.execute(
        "SELECT s.print_from AS sp, g.print_from AS gp FROM storage_slots s "
        "LEFT JOIN storage_groups g ON g.id = s.group_id WHERE s.id = ?", (place["slot_id"],)
    ).fetchone()
    if row is None:
        return False
    return bool(row["sp"] if row["sp"] is not None else row["gp"])


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


class FeedTracker:
    """Side effects for the state machine. All methods take an open db connection."""

    def __init__(self, bus=None, link=None, clock=time.monotonic, engine=None):
        self.engine = engine                     # UsageEngine: to note colorMatch on the running print
        self._color_match_saved_for = None
        self.machine = FeedStateMachine()
        self.bus = bus
        self.link = link
        self.clock = clock
        self.feed_state = 0
        self.pending: dict | None = None        # {"spool_id", "since", "expires"}
        self.ask: dict | None = None            # printer loaded / changed filament, which spool?
        self.last_event: dict | None = None     # {"at", "message", "spool_id", "undo_spool_id"}
        self.last_external: dict | None = None
        self.ignore_external_until = 0.0
        self.cfs_sync = True
        self._cfs_sent: dict[int, tuple] = {}   # slot_no -> (payload key, when)
        self.cfs_results: dict[int, dict] = {}  # slot_no -> last write result (for /feed status)
        self.toolhead_slot: int | None = None   # the slot the K2 says feeds the nozzle
        self._toolhead_key = None
        self._last_slot: int | None = None      # the last slot the K2 named, kept through a load / unload
        # CFS swaps (Jake's log, 30 Nov): materialDetector1 goes 1 (old slot unloading), the old
        # slot's selected drops ~10 s later, materialDetector1 goes 0 (next one loading), and
        # the new slot's selected comes on ~10 s after that. feedState stays 0 throughout.
        self.detector = 0
        self._released_at: float | None = None  # when the K2 stopped naming any slot
        self._detector_at: float | None = None  # last time materialDetector1 was 1 (a swap)
        self._detector_since: float | None = None  # when it last went 0 -> 1
        # after a swap the K2 names the new slot, then purges it into the chute; the gcode file
        # doesn't move on until that's done (virtual_sdcard.file_position, fed in from Moonraker)
        self.file_position: int | None = None
        self._purge_since: float | None = None
        self._purge_ref: int | None = None
        self._now = 0.0

    # ---- called by the API
    def set_pending(self, spool_id: int) -> None:
        now = self.clock()
        self.pending = {"spool_id": spool_id, "since": _now_iso(), "expires": now + PENDING_S}
        self.ask = None
        self.ignore_external_until = now + 30  # our own write of the printer's filament

    def cancel_pending(self) -> None:
        self.pending = None

    def dismiss_ask(self) -> None:
        self.ask = None

    def our_write(self) -> None:
        self.ignore_external_until = self.clock() + 30

    # ---- called by the poll loop with a fresh Creality state (or None)
    def process(self, conn, state: dict | None) -> list[str]:
        events: list[str] = []
        now = self.clock()
        if self.pending and now > self.pending["expires"]:
            spool = inventory.get_spool(conn, self.pending["spool_id"])
            self._event(f"Gave up waiting for {_name(spool)} to be loaded on the printer.")
            self.pending = None
            events.append("pending_expired")
        if not state:
            return events

        if "feedState" in state:
            self.feed_state = state.get("feedState") or 0
            event = self.machine.update(self.feed_state, now)
            if event:
                events.append(event)
                self._handle(conn, event, external_material(state))

        self._save_color_match(conn, state)
        self._sync_cfs(conn, state, now)

        external = external_material(state)
        if external is not None:
            changed = self.last_external is not None and _ext_key(external) != _ext_key(self.last_external)
            self.last_external = external
            if changed and now >= self.ignore_external_until and self.machine.phase is None \
                    and self.pending is None:
                events.append("external_changed")
                self._pick_from_printer(conn, external, "The printer's filament was set to")
        # the Dashboard highlights the slot feeding the nozzle and shows Loading / Unloading:
        # tell open pages when either changes (they reload on any event)
        self._now = now
        if "materialDetector1" in state:
            try:
                self.detector = int(state.get("materialDetector1") or 0)
            except (TypeError, ValueError):
                self.detector = 0
            if self.detector:
                if self._detector_since is None:
                    self._detector_since = now
                self._detector_at = now
            else:
                self._detector_since = None
        slot = selected_slot(state)
        if slot is not None and slot != self.toolhead_slot and self._detector_at is not None \
                and now - self._detector_at < SWAP_S:
            # a new slot named right after a swap: it's purging now
            self._purge_since, self._purge_ref = now, None
        elif self._purge_since is not None:
            pos = self.file_position
            if slot is None or not pos or now - self._purge_since > PURGE_MAX_S:
                if not pos and now - self._purge_since <= PURGE_GUESS_S and slot is not None:
                    pass  # no Moonraker position: keep a short fixed purge
                else:
                    self._purge_since = None
            elif self._purge_ref is None:
                self._purge_ref = pos            # first position seen while purging (frozen)
            elif pos != self._purge_ref:
                self._purge_since = None         # the print moved on: purge done
        if slot is None and self.toolhead_slot is not None:
            self._released_at = now
        elif slot is not None:
            self._released_at = None
        self.toolhead_slot = slot
        if self.toolhead_slot is not None:
            self._last_slot = self.toolhead_slot
        key = (self.toolhead_slot, self._busy_state())
        if key != self._toolhead_key:
            self._toolhead_key = key
            events.append("toolhead_changed")
        if events and self.bus is not None:
            self.bus.publish("feed_changed", self.status_brief())
        return events

    # ---- internals
    def _save_color_match(self, conn, state: dict) -> None:
        """boxsInfo.colorMatch maps each G-code filament (T1A, T1B, ...) to the box/slot the
        printer feeds it from - the real answer to 'which CFS slot did this print use' (SPEC 11
        guess). Saved into prints.box_meta once per print, for fixing slot charging later."""
        active = getattr(self.engine, "active", None) if self.engine is not None else None
        match = ((state or {}).get("boxsInfo") or {}).get("colorMatch")
        if not active or not match or self._color_match_saved_for == active.get("print_id"):
            return
        import json

        row = conn.execute("SELECT box_meta FROM prints WHERE id = ?", (active["print_id"],)).fetchone()
        if row is None:
            return
        try:
            meta = json.loads(row["box_meta"] or "{}")
        except ValueError:
            meta = {}
        meta["color_match"] = match
        with conn:
            conn.execute("UPDATE prints SET box_meta = ? WHERE id = ?", (json.dumps(meta), active["print_id"]))
        self._color_match_saved_for = active["print_id"]


    def _handle(self, conn, event: str, external: dict | None) -> None:
        feeding = storage._feeding_id(conn)
        if event == "unload_done":
            old = feeding if (feeding and (not self.pending or self.pending["spool_id"] != feeding)) else None
            if old:
                storage.unload_spool(conn, old)
                self._event(f"Unloaded {_name(inventory.get_spool(conn, old))} on the printer.", old)
            else:
                self._event("The printer unloaded its filament.")
        elif event == "load_done":
            if self.pending:
                spool_id = self.pending["spool_id"]
                self.pending = None
                storage.set_feeding(conn, spool_id)
                self._event(f"Loaded {_name(inventory.get_spool(conn, spool_id))}.", spool_id)
                self._fix_printer_filament(conn, spool_id, external)
            else:
                self._pick_from_printer(conn, external, "The printer loaded")
        elif event == "load_failed":
            self._event("The printer's load didn't finish - try Load on the printer again.")

    def _pick_from_printer(self, conn, external: dict | None, what: str) -> None:
        matches = match_spools(conn, external)
        close = [m for m in matches if m["colour_distance"] <= COLOUR_TOLERANCE]
        desc = _ext_desc(external)
        if len(close) == 1:
            spool_id = close[0]["id"]
            previous = storage._feeding_id(conn)
            storage.set_feeding(conn, spool_id)
            self.ask = None
            self._event(f"{what} {desc} - picked {_name(close[0])}.", spool_id,
                        undo_spool_id=previous if previous != spool_id else None)
        else:
            self.ask = {
                "at": _now_iso(),
                "message": f"{what} {desc} - which spool is it?",
                "external": external,
                "suggestions": [m["id"] for m in (close or matches)[:6]],
            }

    def _printing(self, state: dict) -> bool:
        if getattr(self.engine, "active", None):
            return True
        if self.machine.phase is not None:
            return True
        # Creality's own print state: 1 printing, 5 paused (ha_creality_ws)
        return state.get("state") in (1, 5)

    def _sync_cfs(self, conn, state: dict, now: float) -> list[int]:
        """Make the K2's CFS slots show the spool SpoolSync has in each slot (colour, type,
        name, brand). Only when any of them differ, never on a slot whose tag the K2 read, never while printing, and the same write at most
        once per CFS_RETRY_S per slot (a tag the printer won't let us override can't loop)."""
        if self.link is None or not self.cfs_sync or self._printing(state):
            return []
        reported = cfs_materials(state)
        if not reported:
            return []
        written = []
        rows = conn.execute(
            "SELECT slot_no, spool_id FROM slots WHERE printer_id = 1 AND slot_no BETWEEN 1 AND 16 "
            "AND spool_id IS NOT NULL").fetchall()
        for row in rows:
            slot_no = row["slot_no"]
            printer = reported.get(slot_no)
            if printer is None:
                continue
            if str(printer.get("state")) == "0" or not printer.get("type"):
                # the slot is empty on the K2 (the spool was just pulled; the watcher clears our
                # side a moment later). Writing a spool into an empty slot fails (seen 18 Dec).
                continue
            if str(printer.get("state")) == "2":
                # the K2 read this slot's RFID tag. A modifyMaterial write turns the slot into a
                # hand-edited one (rfid '0', state 1, editStatus 1): the tag reading is lost and it
                # looks as if the CFS can't read tags (14 Dec). Leave tagged slots alone.
                continue
            spool = inventory.get_spool(conn, row["spool_id"])
            if spool is None or not spool.get("colour_hex"):
                continue
            preset = inventory.get_preset(conn, spool["preset_id"])
            want = material_payload(spool, preset)
            # name + brand too: a tagged spool's slot shows the tag's code name ("Generic PLA")
            same = creality_type(spool.get("material") or "") == printer.get("type") and \
                colour_distance(spool["colour_hex"], printer.get("colour_hex") or "") < 1 and \
                want["name"] == (printer.get("name") or "") and want["vendor"] == (printer.get("vendor") or "")
            if same:
                continue
            key = (spool["id"], spool["colour_hex"].upper(), creality_type(spool.get("material") or ""),
                   want["name"], want["vendor"])
            last = self._cfs_sent.get(slot_no)
            if last and last[0] == key and now - last[1] < CFS_RETRY_S:
                continue
            self._cfs_sent[slot_no] = (key, now)
            try:
                result = self.link.set_cfs_material(slot_no, spool, preset) or {}
                written.append(slot_no)
            except Exception as exc:
                result = {"ok": False, "message": f"write failed: {type(exc).__name__}"}
            self.cfs_results[slot_no] = {"at": _now_iso(), "spool_id": spool["id"],
                                         "ok": bool(result.get("ok")), "message": result.get("message", "")}
        return written

    def _fix_printer_filament(self, conn, spool_id: int, external: dict | None) -> None:
        """After a load the printer may have reset its filament - put ours back if it differs."""
        if self.link is None or external is None:
            return
        spool = inventory.get_spool(conn, spool_id)
        if spool is None:
            return
        same = creality_type(spool.get("material") or "") == external.get("type") and \
            colour_distance(spool.get("colour_hex") or "", external.get("colour_hex") or "") < 1
        if same:
            return
        preset = inventory.get_preset(conn, spool["preset_id"])
        try:
            self.our_write()
            self.link.set_external_material(spool, preset)
        except Exception:
            pass

    def _busy_state(self) -> str | None:
        """loading / unloading from the feed phase; "changing" for a non-zero feedState we haven't
        seen yet (CFS loads may use other values than the external holder's 1-3 / 11-14)."""
        phase = self.machine.phase
        if phase:
            return {"load": "loading", "unload": "unloading"}[phase]
        try:
            fs = int(self.feed_state or 0)
        except (TypeError, ValueError):
            fs = 0
        if fs:
            return "changing"
        # an unload takes ~20 s; at the end of a print the K2 unloads and the flag stays on,
        # so a flag that's been on longer than a swap is just "no filament in the head"
        if self.detector and self._detector_since is not None and self._now - self._detector_since < SWAP_S:
            return "unloading"
        if not self.detector and self.toolhead_slot is None and self._released_at is not None \
                and self._detector_at is not None and self._detector_at >= self._released_at - SWAP_S \
                and self._now - self._released_at < SWAP_S:
            return "loading"
        if self._purge_since is not None and self.toolhead_slot is not None:
            return "purging"
        return None

    def toolhead(self) -> dict:
        """{"slot": n or None, "state": "loaded" | "loading" | "unloading" | "purging" | "changing" | None}
        While it moves the K2 may stop naming a slot, so the last one it named is kept."""
        state = self._busy_state()
        if state == "loading" and self.machine.phase is None:
            # a CFS swap: the K2 names the next slot only once it's loaded
            return {"slot": self.toolhead_slot, "state": state}
        if state is not None:
            return {"slot": self.toolhead_slot if self.toolhead_slot is not None else self._last_slot,
                    "state": state}
        if self.toolhead_slot is not None:
            return {"slot": self.toolhead_slot, "state": "loaded"}
        return {"slot": None, "state": None}

    def _event(self, message: str, spool_id=None, undo_spool_id=None) -> None:
        self.last_event = {"at": _now_iso(), "message": message, "spool_id": spool_id,
                           "undo_spool_id": undo_spool_id}

    def status_brief(self) -> dict:
        return {
            "phase": self.machine.phase,
            "feed_state": self.feed_state,
            "pending": {"spool_id": self.pending["spool_id"], "since": self.pending["since"]} if self.pending else None,
            "ask": self.ask,
            "last_event": self.last_event,
            "cfs_sync": {str(k): v for k, v in sorted(self.cfs_results.items())},
            "toolhead": self.toolhead(),
        }


def _ext_key(ext: dict) -> tuple:
    return (ext.get("type"), ext.get("colour_hex"), ext.get("vendor"), ext.get("name"))


def _ext_desc(ext: dict | None) -> str:
    if not ext:
        return "filament"
    return " ".join(x for x in (ext.get("vendor"), ext.get("type"), ext.get("colour_hex")) if x)


def _name(spool: dict | None) -> str:
    if not spool:
        return "the spool"
    return spool.get("label") or f"spool {spool.get('id')}"
