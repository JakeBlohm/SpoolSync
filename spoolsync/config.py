from __future__ import annotations

import copy
import re
from pathlib import Path

import yaml

MOONRAKER_PORTS = [7125, 4408]

DEFAULTS = {
    "demo": True,
    "database": {
        "path": "data/spoolsync.db",
    },
    "printer": {
        "adapter": "fake",
        "host": "",
        "port": 0,
        "poll_seconds": 5,
        "creality_link": "auto",   # auto = on with the moonraker adapter; true / false to force
        "creality_port": 9999,
    },
    "camera": {
        "go2rtc_url": "",
    },
    "spools": {
        "low_threshold_g": 100,
        "archive_at_g": 5,
        "currency": "£",
        "default_cost_per_kg": 0,   # 0 = none; used for spools whose preset/colour has no Cost per kg
    },
    "api": {
        "token": "",
    },
    "notify": {                  # phone app notifications (spoolsync/notify.py)
        "print_done": True,
        "print_failed": True,
        "print_cancelled": False,
        "paused": True,
        "spool_low": True,
        "swap_stuck": True,
        "swap_stuck_min": 3,
    },
    "updates": {
        "enabled": "auto",   # auto = on unless the fake printer adapter is in use (tests, demo)
    },
    "files": {
        "keep_on_printer": 0,   # newest N gcode files stay on the printer, older ones move to SpoolSync (0 = off)
    },
    "orca": {
        "mix_temps": True,   # one shared recommended nozzle range, so any SpoolSync filaments slice together
    },
    "orca_proxy": {
        "enabled": False,
        "port80": True,   # also listen on port 80 - Orca's Load AMS ignores the :8000 port
    },
    "control": {
        "enabled": True,
        "heater_timeout_min": 30,
        "macros": [
            {"name": "Motors off", "gcode": "M84"},
        ],
    },
}


def deep_merge(a: dict, b: dict) -> dict:
    result = copy.deepcopy(a)
    for key, value in b.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def load_config(path: str | Path) -> dict:
    config_path = Path(path)
    if not config_path.exists():
        return deep_merge(DEFAULTS, {})

    with config_path.open("r", encoding="utf-8") as f:
        parsed = yaml.safe_load(f)

    if not isinstance(parsed, dict):
        parsed = {}

    return deep_merge(DEFAULTS, parsed)


def save_config(path: str | Path, cfg: dict) -> None:
    config_path = Path(path)
    config_path.parent.mkdir(parents=True, exist_ok=True)

    with config_path.open("w", encoding="utf-8") as f:
        yaml.safe_dump(cfg, f, sort_keys=False)


_GO2RTC_URL_RE = re.compile(r"^(.*)/stream\.html\?(?:.*&)?src=([^&]+)")


def camera_parts(cfg: dict) -> tuple[str, str] | None:
    cam = cfg.get("camera", {})
    base = cam.get("go2rtc_base")
    stream = cam.get("stream")
    if base and stream:
        return (str(base).rstrip("/"), str(stream))

    url = cam.get("go2rtc_url")
    if url:
        match = _GO2RTC_URL_RE.match(url)
        if match:
            return (match.group(1), match.group(2))

    return None
