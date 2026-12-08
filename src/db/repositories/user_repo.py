"""User repository (SQLAlchemy 2.0 async) — whitelist & daily image limit queries."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import AgentRun, User


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, user_id: uuid.UUID) -> User | None:
        return await self._session.get(User, user_id)

    async def get_by_telegram_id(self, telegram_id: int) -> User | None:
        stmt = select(User).where(User.telegram_id == telegram_id)
        return await self._session.scalar(stmt)

    async def get_by_email(self, email: str) -> User | None:
        normalized = email.strip().lower()
        if not normalized:
            return None
        stmt = select(User).where(User.email == normalized)
        return await self._session.scalar(stmt)

    async def get_or_create_by_email(
        self,
        email: str,
        *,
        display_name: str | None = None,
        is_active: bool = True,
    ) -> tuple[User, bool]:
        """Return `(user, created)` for an email-authenticated web user."""
        normalized = email.strip().lower()[:255]
        existing = await self.get_by_email(normalized)
        if existing is not None:
            if is_active and not existing.is_active:
                existing.is_active = True
                await self._session.flush()
            return existing, False

        fallback_name = (display_name or normalized.split("@", 1)[0]).strip()[:120] or "Użytkownik"
        user = User(
            telegram_id=None,
            email=normalized,
            display_name=fallback_name,
            is_active=is_active,
        )
        self._session.add(user)
        await self._session.flush()
        return user, True

    async def get_or_create(
        self,
        telegram_id: int,
        display_name: str,
        *,
        is_active: bool = False,
    ) -> tuple[User, bool]:
        """Return `(user, created)`. If user exists and `is_active` is True, activates them."""
        existing = await self.get_by_telegram_id(telegram_id)
        if existing is not None:
            if is_active and not existing.is_active:
                existing.is_active = True
                await self._session.flush()
            return existing, False

        user = User(
            telegram_id=telegram_id,
            display_name=display_name[:120],
            is_active=is_active,
        )
        self._session.add(user)
        await self._session.flush()
        return user, True

    async def list_active_users(self) -> list[User]:
        """Return all active (whitelisted) users ordered by creation time."""
        stmt = select(User).where(User.is_active.is_(True)).order_by(User.created_at.asc())
        return list(await self._session.scalars(stmt))

    async def set_email(self, user_id: uuid.UUID, email: str | None) -> User:
        """Set or clear a user's email address (normalized to lowercase)."""
        user = await self.get_by_id(user_id)
        if user is None:
            raise ValueError(f"User not found: {user_id}")
        normalized = email.strip().lower()[:255] if email and email.strip() else None
        user.email = normalized
        await self._session.flush()
        return user

    async def set_display_name(self, user_id: uuid.UUID, display_name: str) -> User:
        """Update a user's human-friendly display name (used in web header & emails)."""
        user = await self.get_by_id(user_id)
        if user is None:
            raise ValueError(f"User not found: {user_id}")
        cleaned = " ".join(display_name.strip().split())[:120]
        if not cleaned:
            raise ValueError("Imię nie może być puste.")
        user.display_name = cleaned
        await self._session.flush()
        return user

    async def update_notification_prefs(
        self,
        user_id: uuid.UUID,
        updates: dict[str, Any],
    ) -> dict[str, Any]:
        """Merge `updates` into `users.notification_prefs` and persist as a fresh dict."""
        user = await self.get_by_id(user_id)
        if user is None:
            raise ValueError(f"User not found: {user_id}")
        merged = {**(user.notification_prefs or {}), **updates}
        user.notification_prefs = merged
        await self._session.flush()
        return merged

    async def count_photos_today(
        self,
        user_id: uuid.UUID,
        *,
        now: datetime | None = None,
    ) -> int:
        """Count photo ingestion attempts today (UTC) via classifier runs in `agent_runs`."""
        reference_now = now or datetime.now(UTC)
        day_start = reference_now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        stmt = select(func.count(AgentRun.id)).where(
            AgentRun.user_id == user_id,
            AgentRun.trigger_type.in_(("telegram_photo", "web_photo")),
            AgentRun.agent_name == "classifier",
            AgentRun.created_at >= day_start,
        )
        count = await self._session.scalar(stmt)
        return int(count or 0)
