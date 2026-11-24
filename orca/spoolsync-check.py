"""SpoolSync check for OrcaSlicer (Process -> Others -> Post-processing scripts).

Before Orca exports or sends a print, ask SpoolSync whether the loaded spool fits it:
enough filament, the same material, a similar colour. If not, a box asks
"Continue anyway?" - Yes carries on, No stops the export. If SpoolSync can't be reached the
print goes ahead (it never blocks slicing because the server is down).

    pythonw spoolsync-check.py --server http://192.168.178.54:8000   (Orca adds the G-code path)

Options: --token (if SpoolSync has an API token), --no-dialog (print to stderr instead of a box),
--warn-only (never stop the export).
"""
import argparse
import json
import os
import re
import sys
import urllib.request

_GRAMS_PATTERNS = (
    re.compile(r"^;\s*filament used \[g\]\s*=\s*(.+)$", re.IGNORECASE | re.MULTILINE),
    re.compile(r"^;\s*total filament weight \[g\]\s*:\s*(.+)$", re.IGNORECASE | re.MULTILINE),
)
_TYPES_RE = re.compile(r"^;\s*filament_type\s*=\s*(.+)$", re.IGNORECASE | re.MULTILINE)
_COLOUR_RE = re.compile(r"^;\s*filament_colou?r\s*=\s*(.+)$", re.IGNORECASE | re.MULTILINE)
_NAMES_RE = re.compile(r"^;\s*filament_settings_id\s*=\s*(.+)$", re.IGNORECASE | re.MULTILINE)


def _as_int(value, default: int = 0) -> int:
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return default


def parse_grams(text: str) -> list[int]:
    for pattern in _GRAMS_PATTERNS:
        matches = pattern.findall(text)
        if matches:
            grams: list[int] = []
            for match in matches:
                for part in match.split(","):
                    part = part.strip()
                    try:
                        grams.append(int(round(float(part))))
                    except ValueError:
                        continue
            return grams
    return []


def _list(regex, text, upper=False):
    m = regex.search(text)
    if not m:
        return []
    parts = [p.strip().strip('"') for p in re.split(r"[;,]", m.group(1))]
    return [p.upper() if upper else p for p in parts]


def parse_gcode(text: str) -> dict:
    return {
        "grams": parse_grams(text),
        "types": _list(_TYPES_RE, text),
        "colours": _list(_COLOUR_RE, text, upper=True),
        "names": _list(_NAMES_RE, text),
    }


def check_url(server: str) -> str:
    server = server.rstrip("/")
    return server if server.endswith("/api/check") else server + "/api/check"


def default_post_json(url: str, payload: dict, token) -> dict:
    data = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.loads(response.read())


def default_ask(title: str, message: str):
    """Windows Yes/No box. True = continue, False = stop, None = no box possible."""
    if os.name != "nt":
        return None
    try:
        import ctypes

        MB_YESNO, MB_ICONWARNING, MB_TOPMOST, MB_SETFOREGROUND, IDYES = 0x4, 0x30, 0x40000, 0x10000, 6
        flags = MB_YESNO | MB_ICONWARNING | MB_TOPMOST | MB_SETFOREGROUND
        return ctypes.windll.user32.MessageBoxW(None, message, title, flags) == IDYES
    except Exception:
        return None


def warnings_from(response: dict) -> list[str]:
    if isinstance(response.get("warnings"), list) and response["warnings"]:
        return [str(w) for w in response["warnings"]]
    out = []
    for slot in response.get("slots", []) or []:
        if isinstance(slot, dict) and not slot.get("enough", True):
            out.append(
                f"Slot {_as_int(slot.get('slot_no'))} ({slot.get('spool_label', '')}) has "
                f"{_as_int(slot.get('remaining_g'))} g, print needs {_as_int(slot.get('needed_g'))} g"
            )
    if not out and response.get("ok") is False:
        out.append("SpoolSync says the loaded filament doesn't fit this print.")
    return out


def main(argv=None, post_json=None, ask=None) -> int:
    parser = argparse.ArgumentParser(description="Check a G-code file against SpoolSync's loaded spool.")
    parser.add_argument("gcode_path")
    parser.add_argument("--server", default=os.environ.get("SPOOLSYNC_URL") or "http://127.0.0.1:8000")
    parser.add_argument("--token", default=os.environ.get("SPOOLSYNC_TOKEN") or None)
    parser.add_argument("--warn-only", action="store_true")
    parser.add_argument("--no-dialog", action="store_true")
    args = parser.parse_args(argv)

    try:
        with open(args.gcode_path, "r", encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    except OSError:
        return 0

    payload = parse_gcode(text)
    if not payload["grams"]:
        return 0

    try:
        response = (post_json or default_post_json)(check_url(args.server), payload, args.token)
    except (OSError, ValueError):
        return 0  # SpoolSync unreachable: never block the export
    if not isinstance(response, dict):
        return 0

    warnings = warnings_from(response)
    if not warnings:
        return 0

    message = "\n\n".join(warnings) + "\n\nContinue anyway?"
    answer = None
    if not args.no_dialog and not args.warn_only:
        answer = (ask or default_ask)("SpoolSync - check the filament", message)
    if answer is True:
        return 0
    if sys.stderr is not None:  # None under pythonw
        for w in warnings:
            print(("WARNING: " if args.warn_only else "") + w, file=sys.stderr)
    if args.warn_only:
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
