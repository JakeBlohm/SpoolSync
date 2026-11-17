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


def _as_int(value, default: int = 0) -> int:
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return default


def _values_from_match(value: str) -> list[int]:
    values: list[int] = []
    for part in value.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            values.append(int(round(float(part))))
        except ValueError:
            continue
    return values


def parse_grams(text: str) -> list[int]:
    for pattern in _GRAMS_PATTERNS:
        matches = pattern.findall(text)
        if matches:
            grams: list[int] = []
            for match in matches:
                grams.extend(_values_from_match(match))
            return grams
    return []


def default_post_json(url: str, payload: dict, token: str | None) -> dict:
    data = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"

    request = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(request, timeout=5) as response:
        body = response.read()
    return json.loads(body)


def main(argv=None, post_json=None) -> int:
    parser = argparse.ArgumentParser(
        description="Check SpoolSync filament availability for a G-code file."
    )
    parser.add_argument("gcode_path")
    parser.add_argument(
        "--server",
        default=os.environ.get("SPOOLSYNC_URL") or "http://127.0.0.1:8000",
    )
    parser.add_argument("--token", default=None)
    parser.add_argument("--warn-only", action="store_true")
    args = parser.parse_args(argv)

    try:
        with open(args.gcode_path, "r", encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    except OSError:
        return 0

    grams = parse_grams(text)
    if not grams:
        return 0

    payload = {"grams": grams}
    if post_json is None:
        post_json = default_post_json

    try:
        response = post_json(args.server, payload, args.token)
    except OSError:
        return 0

    if not isinstance(response, dict):
        return 0

    if response.get("ok"):
        return 0

    short_slots = 0
    for slot in response.get("slots", []):
        if not isinstance(slot, dict):
            continue
        if slot.get("enough"):
            continue

        slot_no = _as_int(slot.get("slot_no"))
        spool_label = str(slot.get("spool_label", ""))
        remaining_g = _as_int(slot.get("remaining_g"))
        needed_g = _as_int(slot.get("needed_g"))

        line = (
            f"Slot {slot_no} ({spool_label}) "
            f"has {remaining_g} g, print needs {needed_g} g"
        )
        if args.warn_only:
            line = f"WARNING: {line}"

        print(line, file=sys.stderr)
        short_slots += 1

    if short_slots:
        return 0 if args.warn_only else 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
