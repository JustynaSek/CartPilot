"""Repository for tracking already-ingested flyers (`ingested_flyers` table)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import IngestedFlyer


class IngestedFlyerRepository:
    """Async SQLAlchemy 2.0 repository for flyer deduplication tracking."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_existing_hashes(self, flyer_hashes: Sequence[str]) -> set[str]:
        """Return the subset of `flyer_hashes` that have already been ingested."""
        if not flyer_hashes:
            return set()
        stmt = select(IngestedFlyer.flyer_hash).where(
            IngestedFlyer.flyer_hash.in_(list(flyer_hashes))
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return set(rows)

    async def record(
        self,
        *,
        store_name: str,
        flyer_hash: str,
        title: str,
        source_url: str,
        valid_from: date | None,
        valid_to: date | None,
        pages_processed: int,
        offers_saved: int,
    ) -> None:
        """Idempotently record an ingested flyer (`ON CONFLICT DO NOTHING`)."""
        stmt = (
            pg_insert(IngestedFlyer)
            .values(
                store_name=store_name,
                flyer_hash=flyer_hash,
                title=title[:255],
                source_url=source_url,
                valid_from=valid_from,
                valid_to=valid_to,
                pages_processed=pages_processed,
                offers_saved=offers_saved,
            )
            .on_conflict_do_nothing(index_elements=["flyer_hash"])
        )
        await self._session.execute(stmt)
