"""Watch the CFS slots and log every change: what the K2 reports (RFID, colour, type, name)
next to what SpoolSync has in that slot and what SpoolSync wrote back (cfs_sync).

Made for testing a spool swap (e.g. a tagged spool going into a CFS slot). Read-only: it
never writes to the printer or the database.

On CT 102:  .venv/bin/python tools/cfs_watch.py            (reads /etc/spoolsync/config.yaml)
Output (default /root/cfswatch/): log.txt (one line per change), raw.jsonl (full boxsInfo at
each printer-side change, for tests/fixtures/real/), now.txt (current state, rewritten).
Stops by itself after --hours.
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
import urllib.request
import re
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from spoolsync import cfs_codes, inventory  # noqa: E402
from spoolsync.config import load_config  # noqa: E402
from spoolsync.creality_link import CrealityLink, cfs_materials  # noqa: E402

SLOT_NAMES = {n: f"{(n - 1) // 4 + 1}{'ABCD'[(n - 1) % 4]}" for n in range(1, 17)}
PRINTER_KEYS = ("type", "name", "vendor", "colour_hex", "rfid", "state")


def _stamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def printer_view(state: dict | None) -> dict:
    """slot_no -> the printer's fields we care about (plus percent / selected from the raw)."""
    out = {}
    for slot_no, mat in cfs_materials(state).items():
        out[slot_no] = {k: mat.get(k) for k in PRINTER_KEYS}
    boxes = ((state or {}).get("boxsInfo") or {}).get("materialBoxs") or []
    cfs = sorted((b for b in boxes if isinstance(b, dict) and b.get("type") == 0), key=lambda b: b.get("id", 0))
    for unit, box in enumerate(cfs[:4]):
        mats = sorted((m for m in box.get("materials") or [] if isinstance(m, dict)), key=lambda m: m.get("id", 0))
        for index, mat in enumerate(mats[:4]):
            slot = out.get(unit * 4 + index + 1)
            if slot is not None:
                slot["percent"] = mat.get("percent")
                slot["selected"] = mat.get("selected")
    return out


# values that change all the time and say nothing about feeding
NOISY = re.compile(r"temp|time|pos|speed|fan|progress|layer|flow|usage|light|video|curr|elapse|remain|percent|humid|connectionCount|usedMaterialLength|accel|cornerVelocity|velocityLimits", re.I)


def k2_scalars(state: dict | None) -> dict:
    """Every other plain value the K2 reports (top level and per CFS box, not per slot), to
    find a signal for CFS loading / unloading: feedState stays 0 for those (Jake, 30 Nov)."""
    out: dict[str, object] = {}
    for key, value in (state or {}).items():
        if key != "boxsInfo" and not isinstance(value, (dict, list)) and not NOISY.search(key):
            out[key] = value
    info = (state or {}).get("boxsInfo") or {}
    for key, value in info.items():
        if not isinstance(value, (dict, list)) and not NOISY.search(key):
            out[f"boxsInfo.{key}"] = value
    for box in info.get("materialBoxs") or []:
        if not isinstance(box, dict):
            continue
        for key, value in box.items():
            if not isinstance(value, (dict, list)) and not NOISY.search(key):
                out[f"box{box.get('id')}.{key}"] = value
    return out


def spoolsync_view(conn: sqlite3.Connection | None) -> dict:
    """slot_no -> SpoolSync's spool in that CFS slot ({} = empty)."""
    out: dict[int, dict] = {}
    if conn is None:
        return out
    rows = conn.execute("SELECT slot_no, spool_id FROM slots WHERE printer_id = 1 AND slot_no BETWEEN 1 AND 16").fetchall()
    for row in rows:
        spool = inventory.get_spool(conn, row["spool_id"]) if row["spool_id"] else None
        out[row["slot_no"]] = {"id": spool["id"], "label": spool.get("label") or "", "colour_hex": spool.get("colour_hex"),
                               "tag_uid": spool.get("tag_uid") or ""} if spool else {}
    return out


def tag_owner(conn: sqlite3.Connection | None, rfid: str) -> str:
    """What the printer's rfid field means: a Creality material code (the K2 reports e.g.
    '00001' for a generic slot) or, if a spool has it as its tag uid, that spool."""
    rfid = str(rfid or "")
    if not rfid:
        return ""
    bits = []
    try:
        name = cfs_codes.name_of(rfid)
        if name:
            bits.append(f"material code {rfid} = {name}")
    except Exception:
        pass
    if conn is not None:
        try:
            spool = inventory.get_spool_by_uid(conn, rfid)
        except Exception:
            spool = None
        if spool:
            bits.append(f"spool #{spool['id']} {spool.get('label', '')}")
    return "; ".join(bits) or "unknown code"


def fetch_feed(api: str, token: str) -> dict:
    req = urllib.request.Request(api.rstrip("/") + "/api/feed",
                                 headers={"Authorization": f"Bearer {token}"} if token else {})
    try:
        with urllib.request.urlopen(req, timeout=4) as resp:
            return json.loads(resp.read())
    except Exception as exc:
        return {"error": f"{type(exc).__name__}"}


def describe_printer(p: dict | None) -> str:
    if not p:
        return "-"
    return (f"type={p.get('type')!r} colour={p.get('colour_hex') or '?'} name={p.get('name')!r} "
            f"vendor={p.get('vendor')!r} rfid={p.get('rfid')!r} state={p.get('state')} %={p.get('percent')} "
            f"selected={p.get('selected')}")


def describe_ours(s: dict | None) -> str:
    if not s:
        return "(empty)"
    return f"#{s['id']} {s['label']} {s['colour_hex']}"


def diff_lines(prev: dict, cur: dict, conn) -> list[str]:
    lines = []
    for slot_no in sorted(set(prev.get("printer", {})) | set(cur.get("printer", {}))):
        a, b = prev.get("printer", {}).get(slot_no), cur.get("printer", {}).get(slot_no)
        if a != b:
            line = f"slot {SLOT_NAMES[slot_no]} PRINTER: {describe_printer(b)}"
            if b and b.get("rfid") and (not a or a.get("rfid") != b.get("rfid")):
                line += f"  [tag -> {tag_owner(conn, b['rfid'])}]"
            lines.append(line)
    for slot_no in sorted(set(prev.get("ours", {})) | set(cur.get("ours", {}))):
        a, b = prev.get("ours", {}).get(slot_no), cur.get("ours", {}).get(slot_no)
        if a != b:
            lines.append(f"slot {SLOT_NAMES[slot_no]} SPOOLSYNC: {describe_ours(b)}")
    for slot, result in sorted(cur.get("sync", {}).items()):
        if prev.get("sync", {}).get(slot) != result:
            lines.append(f"slot {SLOT_NAMES.get(int(slot), slot)} SPOOLSYNC WROTE to printer: spool #{result.get('spool_id')} "
                         f"ok={result.get('ok')} {result.get('message', '')}".rstrip())
    if prev.get("event") != cur.get("event") and cur.get("event"):
        lines.append(f"SPOOLSYNC event: {cur['event'].get('message')}")
    if prev.get("ask") != cur.get("ask") and cur.get("ask"):
        lines.append(f"SPOOLSYNC asks: {cur['ask'].get('message')}")
    for key in ("printer_ok", "feed_state", "print_state"):
        if prev.get(key) != cur.get(key):
            lines.append(f"{key} = {cur.get(key)}")
    a, b = prev.get("k2", {}), cur.get("k2", {})
    for key in sorted(set(a) | set(b)):
        if a.get(key) != b.get(key):
            lines.append(f"k2 {key} = {b.get(key)!r}")
    return lines


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=os.environ.get("SPOOLSYNC_CONFIG", "/etc/spoolsync/config.yaml"))
    ap.add_argument("--host", help="printer IP (default: from the config)")
    ap.add_argument("--db", help="SpoolSync database (default: from the config)")
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    ap.add_argument("--out", default="/root/cfswatch")
    ap.add_argument("--every", type=float, default=3.0, help="seconds between checks")
    ap.add_argument("--hours", type=float, default=8.0, help="stop after this long")
    args = ap.parse_args(argv)

    cfg = load_config(args.config) if Path(args.config).exists() else {}
    host = args.host or (cfg.get("printer") or {}).get("host")
    if not host:
        print("no printer host (use --host)")
        return 2
    db_path = args.db or (cfg.get("database") or {}).get("path")
    conn = None
    if db_path and Path(db_path).exists():
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, check_same_thread=False)
        conn.row_factory = sqlite3.Row
    token = (cfg.get("api") or {}).get("token") or ""

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    log = (out / "log.txt").open("a", encoding="utf-8")
    raw = (out / "raw.jsonl").open("a", encoding="utf-8")

    def write(line: str) -> None:
        log.write(f"{_stamp()}  {line}\n")
        log.flush()

    write(f"--- watch started: printer {host}, db {db_path if conn else 'not found'}, every {args.every}s for {args.hours}h")
    link = CrealityLink(host)
    prev: dict = {}
    last_heartbeat = time.monotonic()
    end = time.monotonic() + args.hours * 3600
    while time.monotonic() < end:
        state = link.fetch()
        feed = fetch_feed(args.api, token)
        cur = {
            "printer_ok": state is not None,
            "printer": printer_view(state),
            "ours": spoolsync_view(conn),
            "sync": feed.get("cfs_sync") or {},
            "event": feed.get("last_event"),
            "ask": {"message": (feed.get("ask") or {}).get("message")} if feed.get("ask") else None,
            "feed_state": (state or {}).get("feedState", prev.get("feed_state")),
            "print_state": (state or {}).get("state", prev.get("print_state")),
            "k2": k2_scalars(state),
        }
        if state is None:
            cur["printer"] = prev.get("printer", {})  # a missed poll isn't a slot change
            cur["k2"] = prev.get("k2", {})
        lines = diff_lines(prev, cur, conn)
        if not prev:
            lines = [f"baseline {l}" for l in lines]
        for line in lines:
            write(line)
        if state is not None and (not prev or cur["printer"] != prev.get("printer")):
            raw.write(json.dumps({"at": _stamp(), "boxsInfo": state.get("boxsInfo")}) + "\n")
            raw.flush()
        if time.monotonic() - last_heartbeat > 1800:
            write("(still watching, no change)" if not lines else "(still watching)")
            last_heartbeat = time.monotonic()
        now_lines = [f"{_stamp()}  printer reachable: {cur['printer_ok']}"]
        for slot_no in range(1, 17):
            if slot_no in cur["printer"] or cur["ours"].get(slot_no):
                now_lines.append(f"{SLOT_NAMES[slot_no]}  printer: {describe_printer(cur['printer'].get(slot_no))}")
                now_lines.append(f"    spoolsync: {describe_ours(cur['ours'].get(slot_no))}")
        (out / "now.txt").write_text("\n".join(now_lines) + "\n", encoding="utf-8")
        prev = cur
        time.sleep(args.every)
    write("--- watch stopped (time up)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
