from __future__ import annotations

from datetime import datetime, timedelta

OBJECTS = [
    "print_stats",
    "toolhead",
    "extruder",
    "heater_bed",
    "temperature_sensor chamber_temp",
    "output_pin LED",
    "output_pin fan0",
]


class ControlError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _number(value, default: float = 0.0) -> float:
    try:
        if value is None:
            return float(default)
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _is_busy(status: dict) -> bool:
    state = (status.get("print_stats") or {}).get("state", "")
    return state in ("printing", "paused")


def _require_ready(adapter) -> dict:
    status = adapter.query(OBJECTS)
    if status is None:
        raise ControlError(502, "printer unreachable")
    if _is_busy(status):
        raise ControlError(409, "printer is busy")
    return status


def _temperature(obj: dict) -> float:
    """Klipper reports the current reading as `temperature` (heaters and temperature_sensor
    objects alike) - not `temp`, which made every reading show 0 °C on the real K2."""
    return round(_number(obj.get("temperature")), 1)


def status(adapter) -> dict:
    data = adapter.query(OBJECTS)
    if data is None:
        return {"online": False}

    toolhead = data.get("toolhead") or {}
    extruder = data.get("extruder") or {}
    bed = data.get("heater_bed") or {}
    chamber = data.get("temperature_sensor chamber_temp") or {}
    led = data.get("output_pin LED") or {}
    fan0 = data.get("output_pin fan0") or {}

    position = list(toolhead.get("position") or [0.0, 0.0, 0.0])
    while len(position) < 3:
        position.append(0.0)
    position = [_number(value) for value in position[:3]]

    return {
        "online": True,
        "state": (data.get("print_stats") or {}).get("state", "offline"),
        "homed_axes": toolhead.get("homed_axes") or "",
        "position": position,
        "extruder": {
            "temp": _temperature(extruder),
            "target": _number(extruder.get("target")),
        },
        "bed": {
            "temp": _temperature(bed),
            "target": _number(bed.get("target")),
        },
        "chamber_temp": _temperature(chamber),
        "light": _number(led.get("value")) > 0,
        "part_fan": _number(fan0.get("value")),
    }


def home(adapter, axes: str) -> bool:
    if axes == "XYZ":
        script = "G28"
    elif axes == "XY":
        script = "G28 X Y"
    elif axes == "Z":
        script = "G28 Z"
    else:
        raise ValueError("axes must be XYZ, XY or Z")

    _require_ready(adapter)
    return adapter.run_gcode(script)


def jog(adapter, axis: str, distance) -> bool:
    if axis not in ("X", "Y", "Z"):
        raise ValueError("axis must be X, Y or Z")

    try:
        distance_value = float(distance)
    except (TypeError, ValueError):
        raise ValueError("distance must be a number") from None

    allowed = (0.1, 1.0, 10.0, 50.0)
    if axis == "Z":
        allowed = (0.1, 1.0, 10.0)
    if round(abs(distance_value), 1) not in allowed:
        raise ValueError("distance must be one of 0.1, 1, 10 or 50")

    data = _require_ready(adapter)
    homed_axes = (data.get("toolhead") or {}).get("homed_axes") or ""
    if axis not in homed_axes:
        raise ControlError(409, "home first")

    feedrate = 6000 if axis in ("X", "Y") else 600
    script = f"G91\nG1 {axis}{distance_value:g} F{feedrate}\nG90"
    return adapter.run_gcode(script)


def set_temp(adapter, heater: str, target) -> bool:
    try:
        target_value = float(target)
    except (TypeError, ValueError):
        raise ValueError("target must be a number") from None

    if heater == "extruder":
        if target_value < 0 or target_value > 300:
            raise ValueError("extruder target must be between 0 and 300")
        script = f"M104 S{target_value:g}"
    elif heater == "bed":
        if target_value < 0 or target_value > 100:
            raise ValueError("bed target must be between 0 and 100")
        script = f"M140 S{target_value:g}"
    else:
        raise ValueError("heater must be extruder or bed")

    return adapter.run_gcode(script)


def set_light(adapter, on: bool) -> bool:
    value = 1 if on else 0
    return adapter.run_gcode(f"SET_PIN PIN=LED VALUE={value}")


def run_macro(adapter, cfg: dict, name: str) -> bool:
    _require_ready(adapter)

    macros = (cfg or {}).get("control", {}).get("macros", [])
    for macro in macros:
        if macro.get("name") == name:
            return adapter.run_gcode(macro.get("gcode", ""))

    raise ValueError("unknown macro")


class HeaterGuard:
    """Turns heaters off again if they were switched on from SpoolSync and no print starts.

    Heating the nozzle from work and forgetting would otherwise leave it hot for hours.
    `arm()` on every temperature set above 0; `tick()` runs with the watcher poll. A print
    starting disarms it (the print owns the heaters from then on)."""

    def __init__(self, timeout_min: float = 30):
        self.timeout = timedelta(minutes=float(timeout_min))
        self.armed_at: datetime | None = None
        self.message = ""

    def arm(self, now: datetime | None = None) -> None:
        self.armed_at = now or datetime.now()
        self.message = ""

    def tick(self, adapter, state: str, now: datetime | None = None) -> bool:
        """Returns True when it switched the heaters off."""
        if self.armed_at is None:
            return False
        if state in ("printing", "paused"):
            self.armed_at = None
            return False
        now = now or datetime.now()
        if now - self.armed_at < self.timeout:
            return False
        if not adapter.run_gcode("M104 S0\nM140 S0"):
            return False  # printer unreachable - try again next tick
        minutes = int(self.timeout.total_seconds() // 60)
        self.armed_at = None
        self.message = (f"Heaters switched off at {now:%H:%M} - no print started within "
                        f"{minutes} min of setting them from SpoolSync.")
        return True

    def info(self) -> dict:
        off_at = self.armed_at + self.timeout if self.armed_at else None
        return {
            "auto_off_at": off_at.isoformat(timespec="seconds") if off_at else None,
            "message": self.message,
        }
