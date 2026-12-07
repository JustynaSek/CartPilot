"""Repository for one-time email magic login codes (`auth_codes` table)."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import AuthCode


class AuthCodeRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        *,
        email: str,
        code_hash: str,
        expires_at: datetime,
    ) -> AuthCode:
        row = AuthCode(
            email=email.strip().lower()[:255],
            code_hash=code_hash,
            expires_at=expires_at,
        )
        self._session.add(row)
        await self._session.flush()
        return row

    async def get_latest_active(
        self,
        email: str,
        *,
        now: datetime | None = None,
    ) -> AuthCode | None:
        """Return the most recent unconsumed, unexpired code for `email`."""
        ref_now = now or datetime.now(UTC)
        stmt = (
            select(AuthCode)
            .where(
                AuthCode.email == email.strip().lower(),
                AuthCode.consumed_at.is_(None),
                AuthCode.expires_at > ref_now,
            )
            .order_by(AuthCode.created_at.desc())
            .limit(1)
        )
        return await self._session.scalar(stmt)

    async def increment_attempts(self, auth_code: AuthCode) -> int:
        auth_code.attempts += 1
        await self._session.flush()
        return auth_code.attempts

    async def mark_consumed(
        self,
        auth_code: AuthCode,
        *,
        now: datetime | None = None,
    ) -> None:
        auth_code.consumed_at = now or datetime.now(UTC)
        await self._session.flush()
