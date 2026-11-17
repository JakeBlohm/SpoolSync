from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from . import __version__


def create_app(config_path=None) -> FastAPI:
    app = FastAPI()

    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True, "version": __version__}

    app.mount("/", StaticFiles(directory=Path(__file__).resolve().parent.parent / "site", html=True))
    return app


app = create_app()
