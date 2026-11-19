import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


def default_fetch(url, headers=None) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.read()
    except Exception:
        return 0, b""


def find_port(host, fetch, ports=(7125, 4408)) -> int | None:
    for port in ports:
        status, _ = fetch(f"http://{host}:{port}/server/info")
        if status == 200:
            return port
    return None


def first_lines(text: str, n: int) -> str:
    lines = text.splitlines()
    return "\n".join(lines[:n])


def last_lines(text: str, n: int) -> str:
    if n <= 0:
        return ""
    lines = text.splitlines()
    return "\n".join(lines[-n:])


def main(argv=None, fetch=None) -> int:
    if fetch is None:
        fetch = default_fetch

    parser = argparse.ArgumentParser(description="Probe a Creality K2 Moonraker endpoint.")
    parser.add_argument("host")
    parser.add_argument("--out", default="probe_output")
    args = parser.parse_args(argv)

    port = find_port(args.host, fetch)
    if port is None:
        print("No Moonraker on 7125 or 4408")
        return 2

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    base = f"http://{args.host}:{port}"
    summary_lines = [f"port={port}"]
    steps: dict[str, str] = {}

    def write_json(name: str, data) -> None:
        (out_dir / name).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    def write_null(name: str) -> None:
        (out_dir / name).write_text("null\n", encoding="utf-8")

    def fetch_json(url: str, name: str, headers=None):
        status, body = fetch(url, headers=headers)
        if status == 200:
            try:
                data = json.loads(body.decode("utf-8", errors="replace"))
            except Exception:
                data = None
            if data is None:
                write_null(name)
                steps[name] = "failed"
            else:
                write_json(name, data)
                steps[name] = "ok"
            return data
        write_null(name)
        steps[name] = "failed"
        return None

    fetch_json(f"{base}/server/info", "server_info.json")
    fetch_json(f"{base}/printer/objects/list", "objects_list.json")
    query_raw = fetch_json(f"{base}/printer/objects/query?box&print_stats&virtual_sdcard", "query_raw.json")

    status_obj = {}
    if isinstance(query_raw, dict):
        result = query_raw.get("result")
        if isinstance(result, dict):
            candidate = result.get("status")
            if isinstance(candidate, dict):
                status_obj = candidate

    for key in ("box", "print_stats", "virtual_sdcard"):
        value = status_obj.get(key)
        if value is None:
            write_null(f"{key}.json")
            steps[f"{key}.json"] = "missing"
        else:
            write_json(f"{key}.json", value)
            steps[f"{key}.json"] = "ok"

    print_stats = status_obj.get("print_stats")
    filename = None
    if isinstance(print_stats, dict):
        candidate = print_stats.get("filename")
        if isinstance(candidate, str) and candidate:
            filename = candidate

    if filename is None:
        status, body = fetch(f"{base}/server/files/list?root=gcodes")
        if status == 200:
            try:
                data = json.loads(body.decode("utf-8", errors="replace"))
            except Exception:
                data = None
            files = None
            if isinstance(data, dict):
                candidate = data.get("result")
                if isinstance(candidate, list):
                    files = candidate
            if isinstance(files, list):
                candidates = [
                    entry
                    for entry in files
                    if isinstance(entry, dict)
                    and isinstance(entry.get("path"), str)
                    and entry.get("path")
                ]
                if candidates:
                    def modified_key(entry: dict):
                        modified = entry.get("modified")
                        if isinstance(modified, (int, float)) and not isinstance(modified, bool):
                            return modified
                        return -1

                    filename = max(candidates, key=modified_key).get("path")

    if filename is not None:
        gcode_url = f"{base}/server/files/gcodes/{urllib.parse.quote(filename, safe='/')}"
        gcode_targets = (
            ("gcode_head.txt", {"Range": "bytes=0-262143"}, first_lines),
            ("gcode_tail.txt", {"Range": "bytes=-262144"}, last_lines),
        )
        for name, headers, line_selector in gcode_targets:
            status, body = fetch(gcode_url, headers=headers)
            if status in (200, 206):
                text = body.decode("utf-8", errors="replace")
                (out_dir / name).write_text(line_selector(text, 300) + "\n", encoding="utf-8")
                steps[name] = "ok"
            else:
                (out_dir / name).write_text("", encoding="utf-8")
                steps[name] = "failed"
    else:
        for name in ("gcode_head.txt", "gcode_tail.txt"):
            (out_dir / name).write_text("", encoding="utf-8")
            steps[name] = "skipped"

    box = status_obj.get("box")
    if "box" not in status_obj:
        summary_lines.append("box: missing")
    elif not isinstance(box, dict):
        summary_lines.append("box: 0 unit(s) connected")
    elif box.get("state") == "disconnect":
        summary_lines.append("box: disconnected")
    else:
        connected_units = 0
        for unit_no in range(1, 5):
            unit = box.get(f"T{unit_no}")
            if isinstance(unit, dict) and unit.get("state") not in ("None", "-1"):
                connected_units += 1
        summary_lines.append(f"box: {connected_units} unit(s) connected")

    def has_40_char_record(value) -> bool:
        if isinstance(value, str):
            return len(value) == 40 and value.isalnum()
        if isinstance(value, dict):
            return any(has_40_char_record(item) for item in value.values())
        if isinstance(value, list):
            return any(has_40_char_record(item) for item in value)
        return False

    summary_lines.append(f"tag_record_40: {'yes' if has_40_char_record(box) else 'no'}")
    summary_lines.append(f"filename: {filename if filename is not None else 'none'}")
    for name in (
        "server_info.json",
        "objects_list.json",
        "query_raw.json",
        "box.json",
        "print_stats.json",
        "virtual_sdcard.json",
        "gcode_head.txt",
        "gcode_tail.txt",
    ):
        summary_lines.append(f"{name}: {steps.get(name, 'missing')}")

    (out_dir / "summary.txt").write_text("\n".join(summary_lines) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
