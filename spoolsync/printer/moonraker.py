from __future__ import annotations

import httpx
from urllib.parse import quote

from spoolsync.box import parse_box
from spoolsync.config import MOONRAKER_PORTS
from spoolsync.printer.adapter import PrinterAdapter, PrinterSnapshot


class MoonrakerAdapter(PrinterAdapter):
    name = "moonraker"

    def __init__(
        self,
        host: str,
        port: int = 0,
        client: httpx.Client | None = None,
        timeout: float = 5.0,
    ):
        self._host = host
        self._timeout = timeout
        self._client = client if client is not None else httpx.Client(timeout=timeout)

        if port == 0:
            self._port = MOONRAKER_PORTS[0]
            for candidate in MOONRAKER_PORTS:
                try:
                    response = self._client.get(f"http://{host}:{candidate}/server/info")
                except httpx.HTTPError:
                    continue

                if response.status_code == 200:
                    self._port = candidate
                    break
        else:
            self._port = port

    def _url(self, path: str) -> str:
        return f"http://{self._host}:{self._port}{path}"

    def get_snapshot(self) -> PrinterSnapshot:
        try:
            response = self._client.get(
                self._url("/printer/objects/query?box&print_stats&virtual_sdcard")
            )
            if response.status_code != 200:
                return PrinterSnapshot(connected=False, state="offline")

            data = response.json()
            status = data["result"]["status"]
            print_stats = status.get("print_stats", {})
            virtual_sdcard = status.get("virtual_sdcard", {})
            parsed = parse_box(status.get("box"))
            info = print_stats.get("info") or {}
            if not isinstance(info, dict):
                info = {}

            return PrinterSnapshot(
                connected=True,
                state=print_stats.get("state", "offline"),
                filename=print_stats.get("filename", ""),
                progress=float(virtual_sdcard.get("progress", 0.0) or 0.0),
                slots=parsed["slots"],
                loaded_slot=parsed["loaded_slot"],
                box_meta=parsed.get("meta", {}),
                print_duration=float(print_stats.get("print_duration", 0.0) or 0.0),
                filament_used_mm=float(print_stats.get("filament_used", 0.0) or 0.0),
                file_position=_int(virtual_sdcard.get("file_position")),
                file_size=_int(virtual_sdcard.get("file_size")),
                current_layer=_int(info.get("current_layer")),
                total_layer=_int(info.get("total_layer")),
            )
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            return PrinterSnapshot(connected=False, state="offline")

    def run_gcode(self, script: str) -> bool:
        try:
            response = self._client.post(
                self._url("/printer/gcode/script"),
                json={"script": script},
            )
            return response.status_code == 200
        except httpx.HTTPError:
            return False

    def query(self, objects: list[str]) -> dict | None:
        path = "/printer/objects/query"
        if objects:
            path += "?" + "&".join(quote(object_name) for object_name in objects)

        try:
            response = self._client.get(self._url(path))
            if response.status_code != 200:
                return None

            data = response.json()
            return data["result"]["status"]
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            return None

    def fetch_gcode(self, filename: str) -> str | None:
        if not filename:
            return None

        url = self._url(f"/server/files/gcodes/{quote(filename)}")
        try:
            head = self._client.get(url, headers={"Range": "bytes=0-65535"})
            if head.status_code not in (200, 206):
                return None

            tail = self._client.get(url, headers={"Range": "bytes=-131072"})
            if tail.status_code not in (200, 206):
                return None

            return head.text + "\n" + tail.text
        except httpx.HTTPError:
            return None

    def info(self) -> dict:
        return {"adapter": self.name, "host": self._host, "port": self._port}


def _int(value) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0
