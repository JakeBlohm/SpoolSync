from __future__ import annotations

import asyncio
import json
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .config import load_config
from .db import connect as db_connect, migrate as db_migrate
from .events import EventBus

from spoolsync import api

# changes on every start (an update restarts the server): pages reload when it differs
SERVER_BUILD = str(int(time.time()))


class WsHub:
    def __init__(self):
        self.queues = set()
        self.loop = None

    def publish(self, name, data):
        if self.loop is None:
            return
        for q in list(self.queues):
            self.loop.call_soon_threadsafe(q.put_nowait, {"type": name, "data": data})


def get_conn(request: Request):
    conn = db_connect(request.app.state.db_path)
    try:
        yield conn
    finally:
        conn.close()


def _resolve_db_path(cfg: dict, config_path) -> Path:
    db_path = Path(cfg["database"]["path"])
    if db_path.is_absolute():
        return db_path

    if config_path is not None:
        return Path(config_path).resolve().parent / db_path

    default_config = Path(os.environ.get("SPOOLSYNC_CONFIG", "config.yaml"))
    if default_config.exists():
        return default_config.resolve().parent / db_path

    return Path.cwd() / db_path


def create_app(config_path=None) -> FastAPI:
    if config_path is None:
        config_path = os.environ.get("SPOOLSYNC_CONFIG") or "config.yaml"
    cfg = load_config(config_path)
    db_path = _resolve_db_path(cfg, config_path)

    bus = EventBus()
    hub = WsHub()
    bus.subscribe(hub.publish)
    from .notify import Notifier

    notifier = Notifier(bus)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        conn = None
        task = None
        moisture_task = None
        try:
            Path(app.state.db_path).parent.mkdir(parents=True, exist_ok=True)

            conn = db_connect(app.state.db_path)
            app.state.conn = conn
            notifier.conn = conn
            notifier.cfg_getter = lambda: app.state.cfg
            db_migrate(conn)

            from .presets_seed import seed_presets

            seed_presets(conn)

            if app.state.cfg["demo"]:
                from .demo import seed_demo

                seed_demo(conn, app.state.bus)

            from .moisture import tick_all
            from .printer.adapter import make_adapter
            from .usage import UsageEngine
            from .watcher import Watcher

            adapter = make_adapter(app.state.cfg)
            engine = UsageEngine(
                conn,
                app.state.bus,
                archive_at_g=app.state.cfg["spools"]["archive_at_g"],
            )
            watcher = Watcher(adapter, conn, app.state.bus, engine)

            app.state.adapter = adapter
            from .files import make_files

            from .library import ArchivingFiles

            # printer files + the archive of older ones kept on SpoolSync (library.py)
            app.state.files = ArchivingFiles(make_files(adapter, Path(app.state.db_path).parent),
                                             Path(app.state.db_path).parent / "library")
            if app.state.cfg["demo"] and getattr(app.state.files.backend, "kind", "") == "local":
                from .demo import write_demo_gcode

                write_demo_gcode(app.state.files.backend.root)  # something to open in the 3D preview
            from .catalog import Catalog

            app.state.catalog = Catalog(Path(app.state.db_path).parent)
            app.state.engine = engine
            app.state.watcher = watcher
            app.state.hub.loop = asyncio.get_running_loop()

            await asyncio.to_thread(watcher.tick)

            async def poll() -> None:
                while True:
                    await asyncio.sleep(app.state.cfg["printer"]["poll_seconds"])
                    try:
                        snap = await asyncio.to_thread(watcher.tick)
                        state = getattr(snap, "state", "") if snap is not None else ""
                        await asyncio.to_thread(app.state.heater_guard.tick, adapter, state)
                        feed = getattr(app.state, "feed", None)
                        notifier.tick(snap, feed.toolhead() if feed is not None else None)
                    except Exception as e:
                        print("watcher error:", e)

            task = asyncio.create_task(poll())
            app.state.poll_task = task

            async def moisture_tick() -> None:
                while True:
                    await asyncio.sleep(3600)
                    try:
                        await asyncio.to_thread(tick_all, conn)
                    except Exception as e:
                        print("moisture tick error:", e)

            async def update_check() -> None:
                await asyncio.sleep(60)
                while True:
                    if app.state.updater is not None:
                        try:
                            await asyncio.to_thread(app.state.updater.check)
                        except Exception as e:
                            print("update check error:", e)
                    await asyncio.sleep(6 * 3600)

            app.state.update_task = asyncio.create_task(update_check())

            # Keep only the newest N files on the printer (Files tab setting; 0 = keep everything).
            async def files_trim() -> None:
                from .library import recent_prints

                await asyncio.sleep(120)
                trim_conn = db_connect(app.state.db_path)
                while True:
                    keep = int((app.state.cfg.get("files") or {}).get("keep_on_printer") or 0)
                    snap = getattr(app.state.watcher, "last_snapshot", None)
                    busy = snap and snap.state in ("printing", "paused")
                    # keep > 0: hold the newest N; 0 with an archive left: put everything back
                    if (keep > 0 or app.state.files.has_archive()) and not busy:
                        try:
                            protect = {snap.filename} if snap and snap.filename else set()
                            stats = await asyncio.to_thread(app.state.files.trim, keep,
                                                            recent_prints(trim_conn), protect)
                            if stats.get("archived") or stats.get("restored"):
                                print(f"files: {stats['archived']} moved off the printer, {stats['restored']} put back")
                        except Exception as e:
                            print("files trim error:", e)
                    await asyncio.sleep(600)

            app.state.files_task = asyncio.create_task(files_trim())

            # Orca's Load AMS calls the host on port 80 whatever port is set - answer there too.
            if app.state.cfg["orca_proxy"].get("enabled") and app.state.cfg["orca_proxy"].get("port80", True):
                from . import port80

                app.state.port80 = await port80.start(80, int(os.environ.get("SPOOLSYNC_PORT", "8000")))

            # Timelapses: copy the K2's own videos off the printer (moonraker adapter only).
            app.state.timelapse = None
            tl_cfg = app.state.cfg.get("timelapse", {}) or {}
            if app.state.cfg["printer"].get("adapter") == "moonraker" and app.state.cfg["printer"].get("host") \
                    and tl_cfg.get("enabled", True):
                from .timelapse import TimelapseCopier

                app.state.timelapse = TimelapseCopier(
                    app.state.cfg["printer"]["host"], Path(app.state.db_path).parent,
                    delete_after_copy=tl_cfg.get("delete_after_copy", True))

                async def timelapse_sync() -> None:
                    await asyncio.sleep(90)
                    tl_conn = db_connect(app.state.db_path)
                    while True:
                        snap = getattr(app.state.watcher, "last_snapshot", None)
                        if not (snap and snap.state in ("printing", "paused")):
                            try:
                                stats = await asyncio.to_thread(app.state.timelapse.sync, tl_conn)
                                if stats.get("copied"):
                                    app.state.bus.publish("timelapse", stats)
                            except Exception as e:
                                print("timelapse sync error:", e)
                        await asyncio.sleep(300)

                app.state.timelapse_task = asyncio.create_task(timelapse_sync())

            app.state.feed_task = None
            if app.state.creality is not None:
                from .feed import FeedTracker

                app.state.feed = FeedTracker(bus=app.state.bus, link=app.state.creality,
                                             engine=app.state.engine)
                feed_conn = db_connect(app.state.db_path)
                app.state.feed_conn = feed_conn

                async def feed_poll() -> None:
                    # 2 s so a load/unload (~20-80 s) is never missed between samples
                    while True:
                        await asyncio.sleep(2)
                        try:
                            state = await asyncio.to_thread(app.state.creality.fetch)
                            snap = getattr(getattr(app.state, "watcher", None), "last_snapshot", None)
                            # how far into the gcode the printer is: a purge ends when it moves on
                            app.state.feed.file_position = int(getattr(snap, "file_position", 0) or 0) or None
                            await asyncio.to_thread(app.state.feed.process, feed_conn, state)
                        except Exception as e:
                            print("feed poll error:", e)

                app.state.feed_task = asyncio.create_task(feed_poll())

            moisture_task = asyncio.create_task(moisture_tick())
            app.state.moisture_task = moisture_task

            yield
        finally:
            if task is not None:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
            feed_task = getattr(app.state, "feed_task", None)
            if feed_task is not None:
                feed_task.cancel()
            update_task = getattr(app.state, "update_task", None)
            if update_task is not None:
                update_task.cancel()
            for name in ("timelapse_task", "files_task"):
                t = getattr(app.state, name, None)
                if t is not None:
                    t.cancel()
            p80 = getattr(app.state, "port80", None)
            if p80 is not None:
                p80.close()
            if moisture_task is not None:
                moisture_task.cancel()
                try:
                    await moisture_task
                except asyncio.CancelledError:
                    pass
            proxy_router = getattr(app.state, "orca_proxy_router", None)
            if proxy_router is not None:
                await proxy_router.client.aclose()
            if conn is not None:
                conn.close()

    app = FastAPI(lifespan=lifespan)
    app.state.cfg = cfg
    from .control import HeaterGuard

    app.state.heater_guard = HeaterGuard(cfg.get("control", {}).get("heater_timeout_min", 30))
    app.state.updater = None
    upd = cfg.get("updates", {}).get("enabled", "auto")
    if upd == "auto":
        upd_on = cfg.get("printer", {}).get("adapter") != "fake"
    else:
        upd_on = bool(upd)
    if upd_on:
        from .updater import Updater

        updater = Updater()
        if updater.enabled:
            app.state.updater = updater
    app.state.creality = None
    app.state.feed = None
    printer_cfg = cfg.get("printer", {})
    link_setting = printer_cfg.get("creality_link", "auto")
    link_on = (printer_cfg.get("adapter") == "moonraker" and bool(printer_cfg.get("host"))) \
        if link_setting == "auto" else bool(link_setting)
    if link_on and printer_cfg.get("host"):
        from .creality_link import CrealityLink

        app.state.creality = CrealityLink(printer_cfg["host"], int(printer_cfg.get("creality_port") or 9999))
    app.state.config_path = config_path
    app.state.db_path = db_path
    app.state.bus = bus
    app.state.hub = hub
    app.state.notifier = notifier
    notifier.cfg_getter = lambda: app.state.cfg

    # Orca's OctoPrint-compatible calls can't send our Bearer token, so when the proxy is on
    # its /api/* paths pass through to the printer unauthenticated (like /server/* already do).
    open_paths = {"/api/health"}
    if cfg["orca_proxy"]["enabled"]:
        from .orca_proxy import PROXY_EXACT

        open_paths.update(p for p in PROXY_EXACT if p.startswith("/api/"))

    @app.middleware("http")
    async def revalidate_site_files(request: Request, call_next):
        # The web pages, scripts and styles must always be rechecked: without this the browser
        # guesses a cache lifetime and after an update can mix a new page with an old api.js
        # ("SS.colourName is not a function"). Unchanged files still come back as a cheap 304.
        response = await call_next(request)
        path = request.url.path
        if not path.startswith(("/api/", "/ws", "/rtc/")) and "cache-control" not in response.headers:
            response.headers["Cache-Control"] = "no-cache"
        return response

    @app.middleware("http")
    async def token_middleware(request: Request, call_next):
        token = cfg["api"]["token"]
        if (
            token
            and request.url.path.startswith("/api/")
            and request.url.path not in open_paths
        ):
            if request.headers.get("Authorization") != f"Bearer {token}":
                return JSONResponse(status_code=401, content={"detail": "bad token"})
        return await call_next(request)

    @app.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket):
        token = cfg["api"]["token"]
        if token and websocket.query_params.get("token") != token:
            await websocket.close(code=1008)
            return
        await websocket.accept()
        queue: asyncio.Queue = asyncio.Queue()
        app.state.hub.queues.add(queue)
        async def sender():
            # build: open pages reload themselves when the server was updated / restarted, so
            # their JS never lags the server (a Live page showed "undefined" for a new state)
            await websocket.send_json({"type": "hello", "build": SERVER_BUILD})
            while True:
                await websocket.send_json(await queue.get())

        async def receiver():
            # Notice the browser leaving / the server shutting down straight away. Without this
            # the handler sat in queue.get() and uvicorn waited for it forever on restart, so
            # every update/restart hung until systemd killed it (~90 s) whenever a page was open.
            while True:
                msg = await websocket.receive()
                if msg["type"] == "websocket.disconnect":
                    return

        tasks = [asyncio.create_task(sender()), asyncio.create_task(receiver())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except WebSocketDisconnect:
            pass
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            app.state.hub.queues.discard(queue)

    if cfg["orca_proxy"]["enabled"]:
        from . import orca_proxy

        def _lanes():
            from . import orca

            conn = db_connect(app.state.db_path)
            try:
                return orca.lane_data(conn, bool(app.state.cfg.get("orca", {}).get("mix_temps", True)))
            finally:
                conn.close()

        proxy_router = orca_proxy.make_router(orca_proxy.printer_base_url(cfg), lane_provider=_lanes)
        app.state.orca_proxy_router = proxy_router
        app.include_router(proxy_router)

    app.include_router(api.router)

    @app.get("/orca-tools/{name}")
    def orca_tool(name: str, request: Request):
        """PC helpers for OrcaSlicer: the installer (with this server's address filled in) and
        the two scripts it downloads. Outside /api so they download without a token."""
        from fastapi.responses import PlainTextResponse

        folder = Path(__file__).resolve().parent.parent / "orca"
        files = {"install.ps1": "install-orca-sync.ps1", "spoolsync-orca-sync.py": "spoolsync-orca-sync.py",
                 "spoolsync-check.py": "spoolsync-check.py"}
        if name == "version":
            # the PC helper's version = first 8 hex of SHA-256 of the sync script as served; the
            # BranchLab agent hashes the installed copy the same way (dashboard update button)
            import hashlib

            data = (folder / "spoolsync-orca-sync.py").read_bytes()
            return {"latest": hashlib.sha256(data).hexdigest()[:8]}
        if name not in files:
            return JSONResponse(status_code=404, content={"detail": "not found"})
        if name != "install.ps1":  # served byte-for-byte so the installed copy's hash matches /version
            from fastapi.responses import Response

            return Response((folder / files[name]).read_bytes(), media_type="text/plain; charset=utf-8")
        text = (folder / files[name]).read_text(encoding="utf-8")
        text = text.replace("__SERVER__", str(request.base_url).rstrip("/"))
        return PlainTextResponse(text)

    # the phone app, built by GitHub Actions onto the repo's `app` branch; outside /api so a phone
    # browser can download it without a token
    from .app_download import APK, AppDownload

    app.state.app_download = AppDownload(Path(db_path).parent)

    @app.get("/app/version")
    async def app_version():
        return await asyncio.to_thread(app.state.app_download.info)

    @app.get(f"/app/{APK}")
    async def app_apk():
        from fastapi.responses import FileResponse

        path = await asyncio.to_thread(app.state.app_download.refresh)
        if path is None:
            return JSONResponse(status_code=404, content={"detail": app.state.app_download.last_error
                                                          or "no app build yet"})
        return FileResponse(path, media_type="application/vnd.android.package-archive", filename=APK)

    # camera through SpoolSync when opened by its LAN address (phone app); Caddy serves /rtc on the public site
    from . import rtc_proxy

    rtc_proxy.install(app, lambda: app.state.cfg)

    app.mount(
        "/",
        StaticFiles(directory=Path(__file__).resolve().parent.parent / "site", html=True),
    )
    return app


app = create_app()
