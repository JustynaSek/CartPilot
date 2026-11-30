"""aiogram 3.x middlewares: per-user lock, per-update AsyncSession lifecycle, and whitelist."""

import asyncio
from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from src.core.database import SessionFactory
from src.services.profile_service import ProfileService


class UserLockMiddleware(BaseMiddleware):
    """Serialize updates per `telegram_id` so rapid messages cannot overwrite each other's DB state.

    Must be registered OUTSIDE `DbSessionMiddleware`, so the next message opens a fresh DB
    session only after the previous message has committed its transaction.
    """

    def __init__(self) -> None:
        self._locks: dict[int, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        tg_user = getattr(event, "from_user", None)
        if tg_user is None:
            return await handler(event, data)

        async with self._locks[tg_user.id]:
            return await handler(event, data)


class DbSessionMiddleware(BaseMiddleware):
    """Open an `AsyncSession` for each Telegram update, commit on success, rollback on error."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        async with SessionFactory() as session:
            data["session"] = session
            try:
                result = await handler(event, data)
                await session.commit()
                return result
            except Exception:
                await session.rollback()
                raise


class WhitelistMiddleware(BaseMiddleware):
    """Allow `/start` for everyone; require an active whitelisted user for all other updates."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        # Always let `/start` through so new users can register and receive their telegram_id.
        if isinstance(event, Message) and event.text and event.text.strip().startswith("/start"):
            return await handler(event, data)

        tg_user = getattr(event, "from_user", None)
        if tg_user is None:
            return None

        session = data["session"]
        user = await ProfileService(session).get_user_by_telegram_id(tg_user.id)

        if user is None or not user.is_active:
            notice = (
                f"🔒 Twoje konto (ID: <code>{tg_user.id}</code>) nie jest jeszcze aktywne.\n"
                "Wyślij /start, aby się zarejestrować, lub poproś administratora o aktywację."
            )
            if isinstance(event, Message):
                await event.answer(notice)
            elif isinstance(event, CallbackQuery):
                await event.answer("Konto nieaktywne.", show_alert=True)
            return None

        data["current_user"] = user
        return await handler(event, data)
