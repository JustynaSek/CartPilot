"""Unified production runner: FastAPI (API + Angular SPA) + Telegram bot in one process.

Run with: `uv run python -m src.interfaces.runner`
"""

from __future__ import annotations

import logging
import os

import uvicorn

from src.core.config import get_settings
from src.interfaces.api.app import create_app


def build_production_app():
    """Build the FastAPI app with Telegram bot and GitHub Actions scheduler enabled."""
    settings = get_settings()
    run_bot = os.environ.get("RUN_TELEGRAM_BOT", "true").strip().lower() not in {
        "0",
        "false",
        "no",
    }
    run_scheduler = os.environ.get("RUN_SCHEDULER", "true").strip().lower() not in {
        "0",
        "false",
        "no",
    }
    return create_app(settings, run_telegram_bot=run_bot, run_scheduler=run_scheduler)


def main() -> None:
    settings = get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8000"))
    app = build_production_app()
    uvicorn.run(
        app,
        host=host,
        port=port,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    main()
