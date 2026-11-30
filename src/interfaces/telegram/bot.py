"""Telegram bot entrypoint (long-polling for local development).

Run with: `uv run python -m src.interfaces.telegram.bot`
"""

import asyncio
import logging
import os

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from src.core.config import get_settings
from src.core.database import dispose_engine
from src.interfaces.telegram.handlers import router
from src.interfaces.telegram.middlewares import (
    DbSessionMiddleware,
    UserLockMiddleware,
    WhitelistMiddleware,
)


def create_dispatcher() -> Dispatcher:
    """Create and wire the aiogram 3 Dispatcher with middlewares and routers."""
    dp = Dispatcher()
    # Shared lock instance across messages and inline button callbacks for the same user.
    user_lock_mw = UserLockMiddleware()
    db_mw = DbSessionMiddleware()
    whitelist_mw = WhitelistMiddleware()

    # Order matters (outermost -> innermost): Lock -> DB session -> Whitelist -> Handler.
    dp.message.middleware(user_lock_mw)
    dp.message.middleware(db_mw)
    dp.message.middleware(whitelist_mw)
    dp.callback_query.middleware(user_lock_mw)
    dp.callback_query.middleware(db_mw)
    dp.callback_query.middleware(whitelist_mw)

    dp.include_router(router)
    return dp


async def run_bot() -> None:
    settings = get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    if settings.telegram_bot_token is None:
        raise RuntimeError(
            "TELEGRAM_BOT_TOKEN is not set. Add it to your `.env` file "
            "(create a bot via @BotFather)."
        )

    # Ensure provider SDKs (e.g. google-genai via PydanticAI) see GEMINI_API_KEY from `.env`.
    if settings.gemini_api_key is not None and "GEMINI_API_KEY" not in os.environ:
        os.environ["GEMINI_API_KEY"] = settings.gemini_api_key.get_secret_value()

    bot = Bot(
        token=settings.telegram_bot_token.get_secret_value(),
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = create_dispatcher()

    try:
        logging.getLogger(__name__).info("Starting CartPilot Telegram bot (long-polling)...")
        await dp.start_polling(bot)
    finally:
        await bot.session.close()
        await dispose_engine()


def main() -> None:
    asyncio.run(run_bot())


if __name__ == "__main__":
    main()
