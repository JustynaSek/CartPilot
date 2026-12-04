"""Database retention service — keeps Neon Free Tier slim while preserving distilled memory.

Retention windows (price knowledge is preserved forever in `price_benchmarks`,
and user habits are preserved forever in `user_profiles`):
- Expired `offers`: 3 days past `valid_to`
- `pantry_snapshots`: 14 days
- Abandoned `pending_review` / `rejected` `receipts`: 7 days
- `confirmed` `receipts` (and cascaded `receipt_items`): 120 days
- Telemetry `agent_runs`: 90 days
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from pydantic import BaseModel, ConfigDict
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import AgentRun, Offer, PantrySnapshot, Receipt

OFFER_EXPIRED_GRACE_DAYS = 3
PANTRY_RETENTION_DAYS = 14
STALE_PENDING_RECEIPT_DAYS = 7
CONFIRMED_RECEIPT_RETENTION_DAYS = 120
AGENT_RUN_RETENTION_DAYS = 90


class RetentionSummary(BaseModel):
    """Row counts purged during a retention cleanup pass."""

    model_config = ConfigDict(frozen=True)

    expired_offers_deleted: int = 0
    old_pantry_deleted: int = 0
    stale_pending_receipts_deleted: int = 0
    old_receipts_deleted: int = 0
    old_agent_runs_deleted: int = 0

    @property
    def total_deleted(self) -> int:
        return (
            self.expired_offers_deleted
            + self.old_pantry_deleted
            + self.stale_pending_receipts_deleted
            + self.old_receipts_deleted
            + self.old_agent_runs_deleted
        )


class RetentionService:
    """Purges stale raw rows without ever touching `price_benchmarks` or `user_profiles`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def purge_stale_data(
        self,
        *,
        today: date | None = None,
        now: datetime | None = None,
        offer_grace_days: int = OFFER_EXPIRED_GRACE_DAYS,
        pantry_days: int = PANTRY_RETENTION_DAYS,
        pending_receipt_days: int = STALE_PENDING_RECEIPT_DAYS,
        receipt_days: int = CONFIRMED_RECEIPT_RETENTION_DAYS,
        agent_run_days: int = AGENT_RUN_RETENTION_DAYS,
    ) -> RetentionSummary:
        ref_now = now or datetime.now(UTC)
        ref_today = today or ref_now.date()

        offer_cutoff = ref_today - timedelta(days=offer_grace_days)
        pantry_cutoff = ref_now - timedelta(days=pantry_days)
        pending_cutoff = ref_now - timedelta(days=pending_receipt_days)
        receipt_cutoff = ref_now - timedelta(days=receipt_days)
        run_cutoff = ref_now - timedelta(days=agent_run_days)

        res_offers = await self._session.execute(
            delete(Offer).where(Offer.valid_to < offer_cutoff)
        )
        res_pantry = await self._session.execute(
            delete(PantrySnapshot).where(PantrySnapshot.captured_at < pantry_cutoff)
        )
        res_pending = await self._session.execute(
            delete(Receipt).where(
                Receipt.status.in_(("pending_review", "rejected")),
                Receipt.created_at < pending_cutoff,
            )
        )
        res_receipts = await self._session.execute(
            delete(Receipt).where(
                Receipt.status == "confirmed",
                Receipt.purchased_at < receipt_cutoff,
            )
        )
        res_runs = await self._session.execute(
            delete(AgentRun).where(AgentRun.created_at < run_cutoff)
        )
        await self._session.flush()

        return RetentionSummary(
            expired_offers_deleted=res_offers.rowcount or 0,
            old_pantry_deleted=res_pantry.rowcount or 0,
            stale_pending_receipts_deleted=res_pending.rowcount or 0,
            old_receipts_deleted=res_receipts.rowcount or 0,
            old_agent_runs_deleted=res_runs.rowcount or 0,
        )
