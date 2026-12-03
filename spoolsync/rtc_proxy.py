from __future__ import annotations

"""/rtc/* -> go2rtc on this machine, so the camera also plays when SpoolSync is opened by its LAN
address (the phone app does). On spool.branchlab Caddy answers /rtc itself and adds go2rtc's
password; here go2rtc is reached on 127.0.0.1, which go2rtc lets in without one (local_auth off,
its default). Only on when the camera URL is a /rtc/... path (config camera.go2rtc_url).
Config: camera.go2rtc_local (default http://127.0.0.1:1984)."""

import asyncio

import httpx
from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import Response, StreamingResponse
from starlette.background import BackgroundTask
from starlette.websockets import WebSocketDisconnect

DEFAULT_LOCAL = "http://127.0.0.1:1984"
_HOP = {"connection", "keep-alive", "transfer-encoding", "upgrade", "content-encoding", "content-length",
        "proxy-authenticate", "proxy-authorization", "te", "trailer"}


def enabled(cfg: dict) -> bool:
    url = str((cfg.get("camera") or {}).get("go2rtc_url") or "")
    return url.startswith("/rtc/")


def local_base(cfg: dict) -> str:
    return str((cfg.get("camera") or {}).get("go2rtc_local") or DEFAULT_LOCAL).rstrip("/")


async def _ws_connect(url: str):
    try:
        from websockets.asyncio.client import connect  # websockets >= 13
    except ImportError:  # older websockets
        from websockets import connect
    return await connect(url, max_size=None, open_timeout=10, ping_interval=20)


def install(app: FastAPI, cfg_getter) -> None:
    @app.websocket("/rtc/{path:path}")
    async def rtc_ws(websocket: WebSocket, path: str):
        cfg = cfg_getter()
        if not enabled(cfg):
            await websocket.close(code=1008)
            return
        target = local_base(cfg).replace("http", "ws", 1) + "/" + path
        if websocket.url.query:
            target += "?" + websocket.url.query
        try:
            upstream = await _ws_connect(target)
        except Exception as e:
            print("rtc proxy: can't reach go2rtc:", e)
            await websocket.close(code=1011)
            return
        await websocket.accept()

        async def to_browser():
            async for msg in upstream:
                if isinstance(msg, (bytes, bytearray)):
                    await websocket.send_bytes(bytes(msg))
                else:
                    await websocket.send_text(msg)

        async def to_go2rtc():
            while True:
                msg = await websocket.receive()
                if msg["type"] == "websocket.disconnect":
                    return
                if msg.get("bytes") is not None:
                    await upstream.send(msg["bytes"])
                elif msg.get("text") is not None:
                    await upstream.send(msg["text"])

        tasks = [asyncio.create_task(to_browser()), asyncio.create_task(to_go2rtc())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except (WebSocketDisconnect, Exception):
            pass
        finally:
            for t in tasks:
                t.cancel()
            try:
                await upstream.close()
            except Exception:
                pass
            try:
                await websocket.close()
            except Exception:
                pass

    @app.api_route("/rtc/{path:path}", methods=["GET", "HEAD"])
    async def rtc_http(request: Request, path: str):
        cfg = cfg_getter()
        if not enabled(cfg):
            return Response(status_code=404)
        url = local_base(cfg) + "/" + path
        client = httpx.AsyncClient(timeout=httpx.Timeout(10.0, read=None))
        try:
            req = client.build_request(request.method, url, params=request.query_params)
            upstream = await client.send(req, stream=True)
        except httpx.HTTPError as e:
            await client.aclose()
            return Response(f"go2rtc not reachable: {e}", status_code=502)

        async def close():
            await upstream.aclose()
            await client.aclose()

        headers = {k: v for k, v in upstream.headers.items() if k.lower() not in _HOP}
        return StreamingResponse(upstream.aiter_bytes(), status_code=upstream.status_code, headers=headers,
                                 background=BackgroundTask(close))
