"""FastAPI application factory for CartPilot Web (API + optional built Angular SPA)."""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from src.core.config import Settings, get_settings
from src.core.database import dispose_engine
from src.interfaces.api.routes import router as api_router

logger = logging.getLogger(__name__)


def _mount_spa_frontend(app: FastAPI, dist_dir: Path) -> None:
    """Serve a built Angular SPA from `dist_dir` with `index.html` fallback for client routes."""
    index_file = dist_dir / "index.html"
    if not index_file.is_file():
        logger.info("Frontend dist directory %s not built yet — serving API only.", dist_dir)
        return

    resolved_root = dist_dir.resolve()

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str) -> FileResponse:
        if full_path.startswith("api/") or full_path == "api":
            raise HTTPException(status_code=404, detail="Not Found")
        candidate = (resolved_root / full_path).resolve()
        if full_path and candidate.is_file() and candidate.is_relative_to(resolved_root):
            return FileResponse(candidate)
        return FileResponse(index_file)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the CartPilot FastAPI application."""
    cfg = settings or get_settings()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if cfg.gemini_api_key is not None and "GEMINI_API_KEY" not in os.environ:
            os.environ["GEMINI_API_KEY"] = cfg.gemini_api_key.get_secret_value()
        logger.info("CartPilot FastAPI app starting up...")
        try:
            yield
        finally:
            await dispose_engine()
            logger.info("CartPilot FastAPI app shut down cleanly.")

    fastapi_app = FastAPI(
        title="CartPilot API",
        version="0.1.0",
        description="Multimodal AI shopping assistant REST API (powered by FastAPI + PydanticAI).",
        lifespan=lifespan,
    )

    fastapi_app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @fastapi_app.get("/health", tags=["ops"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    fastapi_app.include_router(api_router)

    if cfg.frontend_dist_dir:
        _mount_spa_frontend(fastapi_app, Path(cfg.frontend_dist_dir))

    return fastapi_app


app = create_app()
