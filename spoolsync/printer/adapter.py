from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class PrinterSnapshot:
    connected: bool
    state: str
    filename: str = ""
    progress: float = 0.0
    slots: list = field(default_factory=list)
    loaded_slot: int | None = None
    box_meta: dict = field(default_factory=dict)
    print_duration: float = 0.0     # seconds actually printing (Klipper print_stats)
    filament_used_mm: float = 0.0
    file_position: int = 0          # bytes of the gcode the printer has read (virtual_sdcard), for the 3D preview
    file_size: int = 0
    current_layer: int = 0          # print_stats.info, when the gcode sets it (SET_PRINT_STATS_INFO)
    total_layer: int = 0


class PrinterAdapter:
    name = "base"

    def get_snapshot(self) -> PrinterSnapshot:
        raise NotImplementedError

    def fetch_gcode(self, filename: str) -> str | None:
        raise NotImplementedError

    def run_gcode(self, script: str) -> bool:
        raise NotImplementedError

    def query(self, objects: list[str]) -> dict | None:
        raise NotImplementedError

    def info(self) -> dict:
        return {"adapter": self.name, "host": "", "port": 0}


def make_adapter(cfg: dict) -> PrinterAdapter:
    adapter_name = cfg["printer"]["adapter"]

    if adapter_name == "fake":
        from spoolsync.printer.fake import FakeAdapter

        return FakeAdapter.demo()
    elif adapter_name == "moonraker":
        from spoolsync.printer.moonraker import MoonrakerAdapter

        return MoonrakerAdapter(cfg["printer"]["host"], cfg["printer"].get("port", 0))
    elif adapter_name == "creality_ws":
        from spoolsync.printer.creality_ws import CrealityWsAdapter

        return CrealityWsAdapter(cfg["printer"]["host"])
    else:
        raise ValueError(f"Unknown adapter: {adapter_name}")
