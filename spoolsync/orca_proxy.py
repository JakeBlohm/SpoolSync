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
    base_url: str, transport: httpx.AsyncBaseTransport | None = None, lane_provider=None
) -> APIRouter:
    """Forward Moonraker calls to the printer. `lane_provider()` (if given) answers Orca's
    Load AMS request - Moonraker's `lane_data` database namespace - from SpoolSync's own spools."""
    client = httpx.AsyncClient(
        timeout=httpx.Timeout(30, read=None),
        transport=transport,
    )
    client.headers.pop("accept-encoding", None)
    router = APIRouter()
    router.client = client

    async def _forward(request: Request) -> StreamingResponse:
        url = base_url + request.url.path
        if request.url.query:
            url += "?" + request.url.query

        headers = {
            key: value
            for key, value in request.headers.items()
            if key.lower() not in HOP_HEADERS and key.lower() != "accept-encoding"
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

    async def _database_item(request: Request):
        if lane_provider is not None and request.method == "GET" \
                and request.query_params.get("namespace") == "lane_data":
            import asyncio

            lanes = await asyncio.to_thread(lane_provider)
            key = request.query_params.get("key")
            if key:
                if key not in lanes:
                    return JSONResponse({"error": {"code": 404, "message": f"Key '{key}' in namespace 'lane_data' not found"}},
                                        status_code=404)
                return {"result": {"namespace": "lane_data", "key": key, "value": lanes[key]}}
            return {"result": {"namespace": "lane_data", "key": None, "value": lanes}}
        return await _forward(request)

    router.add_api_route("/server/database/item", _database_item, methods=methods)

    for prefix in PROXY_PREFIXES:
        router.add_api_route(prefix + "{path:path}", _forward, methods=methods)

    for path in PROXY_EXACT:
        if path == "/websocket":
            continue
        router.add_api_route(path, _forward, methods=methods)

    return router
