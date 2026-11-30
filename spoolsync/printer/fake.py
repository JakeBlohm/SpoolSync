from __future__ import annotations

import json
from pathlib import Path

from spoolsync.box import parse_box
from spoolsync.printer.adapter import PrinterAdapter, PrinterSnapshot


class FakeAdapter(PrinterAdapter):
    name = "fake"

    def __init__(self, snapshots: list[PrinterSnapshot], gcode: dict | None = None):
        self._snapshots = snapshots
        self._gcode = gcode or {}
        self._index = 0
        self.gcode_log: list[str] = []
        self.status: dict | None = None

    def get_snapshot(self) -> PrinterSnapshot:
        if not self._snapshots:
            return PrinterSnapshot(connected=False, state="offline")

        if self._index < len(self._snapshots):
            snapshot = self._snapshots[self._index]
            self._index += 1
            return snapshot

        return self._snapshots[-1]

    def fetch_gcode(self, filename: str) -> str | None:
        return self._gcode.get(filename)

    def run_gcode(self, script: str) -> bool:
        self.gcode_log.append(script)
        if isinstance(self.status, dict):
            if script.startswith("SET_PIN PIN=LED VALUE="):
                self.status["output_pin LED"] = {
                    "value": float(script.rsplit("=", 1)[1])
                }
            eo = self.status.get("exclude_object")
            if script.startswith("EXCLUDE_OBJECT NAME=") and isinstance(eo, dict):
                eo.setdefault("excluded_objects", []).append(script.split("=", 1)[1].upper())
            if script.startswith("G28") and "toolhead" in self.status:
                self.status["toolhead"]["homed_axes"] = "xyz"
        return True

    def query(self, objects: list[str]) -> dict | None:
        return self.status

    @classmethod
    def demo(cls) -> FakeAdapter:
        path = Path(__file__).resolve().parent.parent / "demo_data" / "box_demo.json"
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)

        parsed = parse_box(data["result"]["status"]["box"])
        snapshot = PrinterSnapshot(
            connected=True,
            state="standby",
            slots=parsed["slots"],
            loaded_slot=parsed["loaded_slot"],
        )
        status = {
            "print_stats": {"state": "standby"},
            "toolhead": {"homed_axes": "", "position": [0, 0, 0, 0]},
            "extruder": {"temperature": 24.5, "target": 0},
            "heater_bed": {"temperature": 23.8, "target": 0},
            "temperature_sensor chamber_temp": {"temperature": 25.1},
            "output_pin LED": {"value": 0},
            "output_pin fan0": {"value": 0},
        }
        adapter = cls([snapshot])
        adapter.status = status
        return adapter
