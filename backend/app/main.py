"""Application factory. Run with `aicbm serve` or `uvicorn app.main:create_app --factory`."""

from __future__ import annotations

import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app import __version__
from app.adapters import AdapterRegistry, default_registry
from app.api.routes import router
from app.config import ConfigError, ConfigStore
from app.db import open_database
from app.frontend import default_dist, serve_frontend

# The API has no login, so it only answers requests addressed to this machine. Checking the
# Host header stops web pages from reaching it through DNS rebinding.
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]


def create_app(
    store: ConfigStore | None = None,
    registry: AdapterRegistry | None = None,
    frontend_dist: Path | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.database_path = app.state.store.database_path()
        open_database(app.state.database_path).close()
        yield

    app = FastAPI(
        # The built-in pages load scripts from a CDN, which could then read the vault.
        docs_url=None,
        redoc_url=None,
        title="AI Chat Backup Manager",
        version=__version__,
        lifespan=lifespan,
    )
    app.state.store = store or ConfigStore()
    app.state.registry = registry or default_registry()
    app.state.sync_lock = threading.Lock()
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)
    app.include_router(router)

    @app.exception_handler(ConfigError)
    async def config_error(_: Request, exc: ConfigError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=500)

    dist = frontend_dist or default_dist()
    if dist and (dist / "index.html").is_file():
        serve_frontend(app, dist)  # last, because it answers every other path
    return app
