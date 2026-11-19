from __future__ import annotations

from spoolsync.printer.adapter import PrinterAdapter, PrinterSnapshot


class CrealityWsAdapter(PrinterAdapter):
    """Creality WebSocket fallback adapter (stub).

    TODO: implement the Creality WebSocket protocol used by ha_creality_ws
    (typically port 9999) as a fallback when Moonraker is unavailable.
    TODO: parse box/slot state and print progress from the WebSocket stream.
    TODO: fetch G-code head/tail through the Creality file API if available.
    """

    name = "creality_ws"

    def __init__(self, host: str):
        self._host = host

    def get_snapshot(self) -> PrinterSnapshot:
        return PrinterSnapshot(connected=False, state="offline")

    def fetch_gcode(self, filename: str) -> str | None:
        return None

    def run_gcode(self, script: str) -> bool:
        return False

    def query(self, objects: list[str]) -> dict | None:
        return None

    def info(self) -> dict:
        return {"adapter": self.name, "host": self._host, "port": 0}
