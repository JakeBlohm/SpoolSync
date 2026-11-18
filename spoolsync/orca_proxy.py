from __future__ import annotations

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.background import BackgroundTask

from spoolsync import config

PROXY_PREFIXES = ("/server/", "/printer/", "/machine/", "/access/")
PROXY_EXACT = ("/api/version", "/api/files/local", "/websocket")
HOP_HEADERS = {
    "host",
    "connection",
    "keep-alive",
    "transfer-encoding",
    "te",
    "trailer",
    "upgrade",
    "proxy-authorization",
    "proxy-authenticate",
}


def printer_base_url(cfg: dict) -> str:
    host = cfg["printer"]["host"]
    port = cfg["printer"]["port"]
    if not port:
        port = config.MOONRAKER_PORTS[0]
    return f"http://{host}:{port}"


def make_router(
    base_url: str, transport: httpx.AsyncBaseTransport | None = None
) -> APIRouter:
    client = httpx.AsyncClient(
        timeout=httpx.Timeout(30, read=None),
        transport=transport,
    )
    router = APIRouter()

    async def close_client() -> None:
        await client.aclose()

    router.on_shutdown.append(close_client)

    async def _forward(request: Request) -> StreamingResponse:
        url = base_url + request.url.path
        if request.url.query:
            url += "?" + request.url.query

        headers = {
            key: value
            for key, value in request.headers.items()
            if key.lower() not in HOP_HEADERS
        }

        req = client.build_request(
            request.method,
            url,
            headers=headers,
            content=request.stream(),
        )

        try:
            upstream = await client.send(req, stream=True)
        except (httpx.ConnectError, httpx.TransportError):
            return JSONResponse(
                {"error": "printer unreachable"},
                status_code=502,
            )

        response_headers = {
            key: value
            for key, value in upstream.headers.items()
            if key.lower() not in HOP_HEADERS and key.lower() != "content-encoding"
        }

        return StreamingResponse(
            upstream.aiter_raw(),
            status_code=upstream.status_code,
            headers=response_headers,
            background=BackgroundTask(upstream.aclose),
        )

    methods = ["GET", "POST", "PUT", "DELETE"]

    for prefix in PROXY_PREFIXES:
        router.add_api_route(prefix + "{path:path}", _forward, methods=methods)

    for path in PROXY_EXACT:
        if path == "/websocket":
            continue
        router.add_api_route(path, _forward, methods=methods)

    return router
