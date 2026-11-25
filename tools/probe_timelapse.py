"""Find out how the stock K2 hands out its timelapse videos (no root).

The K2 keeps them in /mnt/UDISK/creality/userdata/delay_image/video/ - not a Moonraker root - so
this tries the ways Creality Print might use: Moonraker file roots, the Creality WebSocket (9999)
with likely request names, and the printer's own web server (port 80).

    python tools/probe_timelapse.py 192.168.178.65            (prints a short report; send it back)
"""
import json
import sys
import time
import urllib.error
import urllib.request

HOST = sys.argv[1] if len(sys.argv) > 1 else "192.168.178.65"


def http(url, limit=600):
    try:
        with urllib.request.urlopen(url, timeout=6) as r:
            body = r.read(200_000)
            ctype = r.headers.get("Content-Type", "")
            return f"{r.status} {ctype} {len(body)}B: " + body[:limit].decode("utf-8", "replace").replace("\n", " ")
    except urllib.error.HTTPError as e:
        return f"HTTP {e.code}"
    except Exception as e:  # noqa: BLE001
        return f"error {type(e).__name__}: {e}"


print("== Moonraker roots")
print(http(f"http://{HOST}:7125/server/files/roots", 1500))
for root in ("timelapse", "video", "videos", "delay_image"):
    print(f"-- root {root}:", http(f"http://{HOST}:7125/server/files/list?root={root}", 300))

print("\n== Creality WebSocket :9999 (every reply key, 6 s per request)")
try:
    from websockets.sync.client import connect
except ImportError:
    connect = None
    print("websockets not installed")
if connect:
    candidates = ["reqVideoList", "videoList", "reqVideoFile", "reqDelayImage", "delayImageList",
                  "reqTimelapseList", "timelapseList", "reqGcodeFile", "reqHistory", "reqHistoryList",
                  "reqPrintObjects", "reqLocalFile", "reqFileList"]
    try:
        with connect(f"ws://{HOST}:9999", open_timeout=5) as ws:
            for name in candidates:
                ws.send(json.dumps({"method": "get", "params": {name: 1}}))
                end = time.monotonic() + 2.5
                got = {}
                while time.monotonic() < end:
                    try:
                        raw = ws.recv(timeout=max(0.05, end - time.monotonic()))
                    except TimeoutError:
                        break
                    try:
                        data = json.loads(raw)
                    except ValueError:
                        continue
                    if isinstance(data, dict):
                        for k, v in data.items():
                            if k not in ("err",) and not k.startswith(("nozzle", "bed", "box", "target", "cur")):
                                got[k] = v
                interesting = {k: v for k, v in got.items()
                               if any(w in k.lower() for w in ("video", "delay", "lapse", "file", "history", "list"))}
                text = json.dumps(interesting)[:900] if interesting else "(nothing new)"
                print(f"-- {name}: {text}")
    except Exception as e:  # noqa: BLE001
        print("ws error:", type(e).__name__, e)

print("\n== Printer web server :80")
for path in ("/", "/downloads/", "/downloads/video/", "/downloads/delay_image/video/", "/video/",
             "/delay_image/video/", "/downloads/humbnail/", "/info"):
    print(f"-- {path}:", http(f"http://{HOST}{path}", 300))


# ---- v2: crawl the printer's /downloads/ listing ------------------------------------------
import re as _re
from html import unescape as _unescape


def listing(path):
    try:
        with urllib.request.urlopen(f"http://{HOST}{path}", timeout=6) as r:
            ctype = r.headers.get("Content-Type", "")
            body = r.read(400_000)
    except urllib.error.HTTPError as e:
        return None, f"HTTP {e.code}"
    except Exception as e:  # noqa: BLE001
        return None, f"error {type(e).__name__}"
    if "text/html" not in ctype:
        return None, f"{ctype} {len(body)}B"
    text = body.decode("utf-8", "replace")
    rows = []
    for m in _re.finditer(r'<a href="([^"]+)">([^<]*)</a>\s*</td>\s*<td[^>]*>([^<]*)</td>\s*<td[^>]*>([^<]*)</td>', text):
        rows.append((_unescape(m.group(1)), _unescape(m.group(2)).strip(), m.group(3).strip(), m.group(4).strip()))
    if not rows:
        rows = [(_unescape(h), _unescape(h), "", "") for h in _re.findall(r'<a href="([^"]+)"', text)]
    return rows, ""


print("\n== /downloads/ crawl (names, date, size)")
seen = set()


def crawl(path, depth):
    if path in seen or depth > 3 or len(seen) > 60:
        return
    seen.add(path)
    rows, note = listing(path)
    if rows is None:
        print(f"{'  ' * depth}{path}: {note}")
        return
    print(f"{'  ' * depth}{path}  ({len(rows)} entries)")
    for href, name, date, size in rows[:25]:
        if href in ("../", "./") or name in ("..", "."):
            continue
        full = href if href.startswith("/") else path + href
        print(f"{'  ' * depth}  - {name}  {date}  {size}")
        if href.endswith("/"):
            crawl(full, depth + 1)
    if len(rows) > 25:
        print(f"{'  ' * depth}  ... {len(rows) - 25} more")


crawl("/downloads/", 0)
for extra in ("/downloads/video", "/downloads/video/index.html"):
    print(f"-- {extra}:", http(f"http://{HOST}{extra}", 200))
