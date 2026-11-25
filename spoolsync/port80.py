"""Also answer on port 80 by passing raw TCP to SpoolSync's own port.

Orca 2.5's "Load AMS"/filament sync (MoonrakerPrinterAgent and CrealityPrintAgent) drops the
port from the printer host and always calls http://<host>/... on port 80 (seen in Orca's log on
25 Nov 2026: "Failed to connect to 192.168.178.54 port 80"). Uploads still use :8000. So
SpoolSync listens on 80 too and forwards each connection to 127.0.0.1:<port>. If port 80 can't
be opened (not root, or already used) it just logs and carries on.
"""
from __future__ import annotations

import asyncio


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except (ConnectionError, asyncio.IncompleteReadError):
        pass
    # pass the half-close on (HTTP clients may shut down their sending side and still read)
    try:
        if writer.can_write_eof():
            writer.write_eof()
    except (OSError, RuntimeError):
        pass


async def start(listen_port: int = 80, target_port: int = 8000, host: str = "0.0.0.0"):
    async def handle(c_reader, c_writer):
        try:
            t_reader, t_writer = await asyncio.open_connection("127.0.0.1", target_port)
        except OSError:
            c_writer.close()
            return
        try:
            await asyncio.gather(_pipe(c_reader, t_writer), _pipe(t_reader, c_writer))
        finally:
            for w in (t_writer, c_writer):
                try:
                    w.close()
                except Exception:
                    pass

    try:
        server = await asyncio.start_server(handle, host, listen_port)
    except OSError as e:
        print(f"port {listen_port} forward not started ({e}) - Orca's Load AMS needs SpoolSync on port 80")
        return None
    print(f"port {listen_port} -> {target_port} forward running (for Orca's filament sync)")
    return server
