"""FastAPI application factory for CartPilot Web (API + optional built Angular SPA)."""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from src.core.config import Settings, get_settings
from src.core.database import dispose_engine
from src.interfaces.api.routes import router as api_router
from src.services.workflow_scheduler import run_workflow_scheduler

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


def create_app(
    settings: Settings | None = None,
    *,
    run_telegram_bot: bool = False,
    run_scheduler: bool = False,
) -> FastAPI:
    """Create and configure the CartPilot FastAPI application.

    When `run_telegram_bot=True` and `TELEGRAM_BOT_TOKEN` is set, runs the aiogram
    long-polling bot inside the same asyncio event loop (saves RAM on a single 512 MB VM).
    When `run_scheduler=True` and `GITHUB_WORKFLOW_TOKEN` is set, also runs the
    lightweight GitHub Actions workflow scheduler inside the same event loop.
    """
    cfg = settings or get_settings()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if cfg.gemini_api_key is not None and "GEMINI_API_KEY" not in os.environ:
            os.environ["GEMINI_API_KEY"] = cfg.gemini_api_key.get_secret_value()

        bot = None
        dp = None
        bot_task: asyncio.Task[None] | None = None
        scheduler_task: asyncio.Task[None] | None = None

        if run_telegram_bot and cfg.telegram_bot_token is not None:
            from aiogram import Bot
            from aiogram.client.default import DefaultBotProperties
            from aiogram.enums import ParseMode

            from src.interfaces.telegram.bot import create_dispatcher

            bot = Bot(
                token=cfg.telegram_bot_token.get_secret_value(),
                default=DefaultBotProperties(parse_mode=ParseMode.HTML),
            )
            dp = create_dispatcher()

            async def _poll_telegram() -> None:
                try:
                    logger.info("Starting CartPilot Telegram bot alongside FastAPI...")
                    await dp.start_polling(bot, handle_signals=False)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("Telegram bot polling stopped with an unexpected error.")

            bot_task = asyncio.create_task(_poll_telegram(), name="cartpilot-telegram-bot")
        elif run_telegram_bot:
            logger.warning("TELEGRAM_BOT_TOKEN not set — running FastAPI Web UI without Telegram.")

        if run_scheduler and cfg.scheduler_enabled and cfg.github_workflow_token is not None:
            scheduler_task = asyncio.create_task(
                run_workflow_scheduler(
                    repo=cfg.github_repo,
                    token=cfg.github_workflow_token.get_secret_value(),
                    ref=cfg.github_workflow_ref,
                ),
                name="cartpilot-workflow-scheduler",
            )
        elif run_scheduler and cfg.scheduler_enabled:
            logger.info(
                "GITHUB_WORKFLOW_TOKEN not set — punctual GitHub Actions scheduler disabled."
            )

        logger.info("CartPilot FastAPI app starting up...")
        try:
            yield
        finally:
            if scheduler_task is not None:
                logger.info("Stopping CartPilot workflow scheduler...")
                scheduler_task.cancel()
                with suppress(asyncio.CancelledError):
                    await scheduler_task
            if dp is not None and bot_task is not None:
                logger.info("Stopping CartPilot Telegram bot...")
                with suppress(RuntimeError):
                    await dp.stop_polling()
                try:
                    await asyncio.wait_for(bot_task, timeout=10.0)
                except (TimeoutError, asyncio.CancelledError):
                    bot_task.cancel()
                    with suppress(asyncio.CancelledError):
                        await bot_task
            if bot is not None:
                await bot.session.close()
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
