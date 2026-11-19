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
        return cls([snapshot])
