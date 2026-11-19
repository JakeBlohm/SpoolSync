#!/usr/bin/env python3
"""Overnight Coder web harness (protected - the worker must not edit it).

  python3 ocd/web_check.py check          load every page, fail on HTTP/JS console errors
  python3 ocd/web_check.py shots <dir>    save desktop + phone screenshots of every page

Starts the app with ./serve.sh (must serve on http://127.0.0.1:8000), or serves ./site
statically if there is no serve.sh. Pages come from .agent/screenshot_plan.json:
  {"pages": ["/", "/about"], "widths": [1280, 390],
   "expect": {"/": ["Dashboard", "Sunlu PETG Black"]}}
"expect" (optional, check mode): text each page's rendered body must contain after its
scripts ran - catches pages that load without errors but render nothing / the wrong data.
Check mode also loads every top-level *.html in site/ (or public/, or .) that the plan does not
list, so a page a milestone just added can't hide a JS error until a manager notices it.
"""
import json
import os
import signal
import socket
import shutil
import subprocess
import sys
import time
from pathlib import Path

PORT = 8000
BASE = f"http://127.0.0.1:{PORT}"


def plan() -> dict:
    p = Path(".agent/screenshot_plan.json")
    d = {"pages": ["/"], "widths": [1280, 390]}
    if p.exists():
        try:
            d.update(json.loads(p.read_text()))
        except Exception:
            pass
    return d


def unlisted_pages(listed: list) -> list:
    """Top-level static .html pages not in the plan (index.html == '/'), sorted, max 20."""
    root = next((Path(d) for d in ("site", "public") if Path(d).is_dir()), Path("."))
    have = {str(p).rstrip("/") or "/" for p in listed}
    extra = []
    for f in sorted(root.glob("*.html")):
        path = "/" if f.name == "index.html" else "/" + f.name
        if path not in have and "/" + f.name not in have:
            extra.append(path)
    return extra[:20]


def start_server() -> subprocess.Popen:
    if Path("serve.sh").exists():
        cmd = ["bash", "serve.sh"]
    else:
        root = "site" if Path("site").is_dir() else "."
        cmd = [sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1",
               "--directory", root]
    free_port()
    # stdin=DEVNULL: an inherited tty/pty stdin kept Aider's pexpect test run waiting for EOF
    # until its 45-min timeout whenever the server outlived check.sh (SpoolSync m13/m14/m17).
    proc = subprocess.Popen(cmd, stdout=open("/tmp/ocd_server.log", "w"),
                            stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                            start_new_session=True)
    for _ in range(60):
        try:
            socket.create_connection(("127.0.0.1", PORT), timeout=1).close()
            return proc
        except OSError:
            if proc.poll() is not None:
                break
            time.sleep(0.5)
    print("FAIL: server did not start on port 8000. Server log:")
    print(Path("/tmp/ocd_server.log").read_text()[-3000:])
    stop_server(proc)
    sys.exit(1)


def free_port() -> None:
    """Kill a server left on PORT by an earlier run, so the check never tests stale code."""
    if shutil.which("fuser"):
        subprocess.run(["fuser", "-k", "-KILL", f"{PORT}/tcp"], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(0.3)


def stop_server(proc: subprocess.Popen) -> None:
    """SIGTERM, then SIGKILL: an app whose shutdown hangs (uvicorn lifespan) must not linger."""
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else "check"
    out_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    from playwright.sync_api import sync_playwright

    cfg = plan()
    if mode == "check":
        cfg["pages"] = list(cfg["pages"]) + unlisted_pages(cfg["pages"])
    proc = start_server()
    problems: list[str] = []
    texts: dict[str, str] = {}  # rendered text per page (first width) for the orchestrator's judge
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            for width in cfg["widths"]:
                page = browser.new_page(viewport={"width": int(width), "height": 900})
                page.on("console", lambda m: problems.append(f"console {m.type}: {m.text}")
                        if m.type == "error" else None)
                page.on("pageerror", lambda e: problems.append(f"JS error: {e}"))
                for path in cfg["pages"]:
                    resp = page.goto(BASE + path, wait_until="networkidle", timeout=20000)
                    if resp is None or resp.status >= 400:
                        problems.append(f"HTTP {resp.status if resp else 'no response'} for {path}")
                    page.wait_for_timeout(800)
                    want = (cfg.get("expect") or {}).get(path) or []
                    try:
                        body = page.inner_text("body")
                    except Exception as e:  # noqa: BLE001
                        body = ""
                        if want:
                            problems.append(f"could not read text of {path}: {e}")
                    if int(width) == int(cfg["widths"][0]):
                        texts[path] = body[:4000]
                    if want:
                        for text in want:
                            if str(text) not in body:
                                problems.append(f"{path} @{width}px: expected text not shown: {text!r}")
                    if mode == "shots" and out_dir:
                        out_dir.mkdir(parents=True, exist_ok=True)
                        name = (path.strip("/").replace("/", "_") or "home") + f"_{width}px.png"
                        page.screenshot(path=str(out_dir / name), full_page=True)
                        print("OCD screenshot:", out_dir / name)
                page.close()
            browser.close()
    finally:
        stop_server(proc)

    if texts and Path(".agent/logs").is_dir():
        try:
            Path(".agent/logs/web_text.json").write_text(json.dumps(texts, indent=1))
        except OSError:
            pass
    for p in dict.fromkeys(problems):
        print("PROBLEM:", p)
    if mode == "check":
        print("WEB CHECK PASSED" if not problems else "WEB CHECK FAILED")
        sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
