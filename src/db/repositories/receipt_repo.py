"""Receipt & receipt item repository (multi-tenant, SQLAlchemy 2.0 async)."""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Receipt, ReceiptItem
from src.domain.cadence import PurchaseRecord
from src.domain.receipt_math import ReceiptValidationResult
from src.domain.schemas import ReceiptExtraction

ReceiptStatus = Literal["pending_review", "confirmed", "rejected"]


class ReceiptRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_with_items(
        self,
        *,
        user_id: uuid.UUID,
        extraction: ReceiptExtraction,
        validation: ReceiptValidationResult,
        status: ReceiptStatus,
        embeddings: Sequence[list[float] | None] | None = None,
    ) -> Receipt:
        """Persist a receipt header and all line items (with optional 768-dim embeddings)."""
        receipt = Receipt(
            user_id=user_id,
            store_name=(extraction.store_name or "Nieznany sklep")[:120],
            store_normalized=(extraction.store_normalized or "inne")[:80],
            purchased_at=extraction.purchased_at or datetime.now(UTC),
            total_amount=(
                extraction.total_amount
                if extraction.total_amount is not None
                else validation.computed_sum
            ),
            computed_sum=validation.computed_sum,
            sum_diff=validation.sum_diff,
            needs_review=status == "pending_review",
            review_reason=validation.reflection_feedback if status == "pending_review" else None,
            status=status,
            raw_extraction=extraction.model_dump(mode="json"),
        )
        self._session.add(receipt)
        await self._session.flush()  # populate receipt.id before creating items

        item_embeddings = (
            list(embeddings) if embeddings is not None else [None] * len(extraction.items)
        )
        for item, vector in zip(extraction.items, item_embeddings, strict=True):
            self._session.add(
                ReceiptItem(
                    receipt_id=receipt.id,
                    user_id=user_id,
                    raw_name=item.raw_name[:255],
                    normalized_name=item.normalized_name[:160],
                    category=item.category[:60],
                    quantity=item.quantity,
                    unit=item.unit[:20],
                    unit_price=item.unit_price,
                    discount_amount=item.discount_amount,
                    total_price=item.total_price,
                    embedding=vector,
                )
            )
        await self._session.flush()
        return receipt

    async def get_by_id_for_user(
        self,
        receipt_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> Receipt | None:
        stmt = select(Receipt).where(Receipt.id == receipt_id, Receipt.user_id == user_id)
        return await self._session.scalar(stmt)

    async def update_status(
        self,
        receipt_id: uuid.UUID,
        user_id: uuid.UUID,
        status: ReceiptStatus,
    ) -> Receipt | None:
        receipt = await self.get_by_id_for_user(receipt_id, user_id)
        if receipt is None:
            return None
        receipt.status = status
        receipt.needs_review = status == "pending_review"
        await self._session.flush()
        return receipt

    async def delete_for_user(self, receipt_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        """Immediately delete a receipt (cascades to `receipt_items`). Returns True if deleted."""
        stmt = delete(Receipt).where(Receipt.id == receipt_id, Receipt.user_id == user_id)
        result = await self._session.execute(stmt)
        await self._session.flush()
        return (result.rowcount or 0) > 0

    async def get_with_items_for_user(
        self,
        receipt_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> tuple[Receipt, list[ReceiptItem]] | None:
        """Load a receipt and its line items for `user_id`."""
        receipt = await self.get_by_id_for_user(receipt_id, user_id)
        if receipt is None:
            return None
        stmt = select(ReceiptItem).where(
            ReceiptItem.receipt_id == receipt.id,
            ReceiptItem.user_id == user_id,
        )
        items = list(await self._session.scalars(stmt))
        return receipt, items

    async def list_confirmed_purchase_records(
        self,
        user_id: uuid.UUID,
        *,
        lookback_days: int = 120,
        now: datetime | None = None,
    ) -> list[PurchaseRecord]:
        """Return recent confirmed line items formatted for `calculate_cadence`."""
        since = (now or datetime.now(UTC)) - timedelta(days=lookback_days)
        stmt = (
            select(ReceiptItem.normalized_name, ReceiptItem.category, Receipt.purchased_at)
            .join(Receipt, ReceiptItem.receipt_id == Receipt.id)
            .where(
                ReceiptItem.user_id == user_id,
                Receipt.user_id == user_id,
                Receipt.status == "confirmed",
                Receipt.purchased_at >= since,
            )
            .order_by(Receipt.purchased_at.asc())
        )
        rows = (await self._session.execute(stmt)).all()
        return [
            PurchaseRecord(
                normalized_name=row.normalized_name,
                category=row.category,
                purchased_at=row.purchased_at,
            )
            for row in rows
        ]

    async def sum_confirmed_spend_last_days(
        self,
        user_id: uuid.UUID,
        *,
        since: datetime,
    ) -> Decimal:
        stmt = select(func.coalesce(func.sum(Receipt.total_amount), 0)).where(
            Receipt.user_id == user_id,
            Receipt.status == "confirmed",
            Receipt.purchased_at >= since,
        )
        total = await self._session.scalar(stmt)
        return Decimal(str(total))

    async def spend_by_store(
        self,
        user_id: uuid.UUID,
        *,
        since: datetime | None = None,
    ) -> list[tuple[str, int, Decimal]]:
        """Return `(store_normalized, visit_count, total_spend)` for confirmed receipts."""
        stmt = (
            select(
                Receipt.store_normalized,
                func.count(Receipt.id).label("visits"),
                func.coalesce(func.sum(Receipt.total_amount), 0).label("total"),
            )
            .where(Receipt.user_id == user_id, Receipt.status == "confirmed")
            .group_by(Receipt.store_normalized)
            .order_by(func.sum(Receipt.total_amount).desc())
        )
        if since is not None:
            stmt = stmt.where(Receipt.purchased_at >= since)
        rows = (await self._session.execute(stmt)).all()
        return [(row.store_normalized, int(row.visits), Decimal(str(row.total))) for row in rows]

    async def spend_by_category(
        self,
        user_id: uuid.UUID,
        *,
        since: datetime | None = None,
    ) -> list[tuple[str, Decimal]]:
        """Return `(category, total_spend)` across confirmed receipt items."""
        stmt = (
            select(
                ReceiptItem.category,
                func.coalesce(func.sum(ReceiptItem.total_price), 0).label("total"),
            )
            .join(Receipt, ReceiptItem.receipt_id == Receipt.id)
            .where(
                ReceiptItem.user_id == user_id,
                Receipt.user_id == user_id,
                Receipt.status == "confirmed",
            )
            .group_by(ReceiptItem.category)
            .order_by(func.sum(ReceiptItem.total_price).desc())
        )
        if since is not None:
            stmt = stmt.where(Receipt.purchased_at >= since)
        rows = (await self._session.execute(stmt)).all()
        return [(row.category, Decimal(str(row.total))) for row in rows]

    async def top_products(
        self,
        user_id: uuid.UUID,
        *,
        limit: int = 30,
    ) -> list[tuple[str, int]]:
        """Return `(normalized_name, purchase_count)` for confirmed receipt items."""
        stmt = (
            select(
                ReceiptItem.normalized_name,
                func.count(ReceiptItem.id).label("cnt"),
            )
            .join(Receipt, ReceiptItem.receipt_id == Receipt.id)
            .where(
                ReceiptItem.user_id == user_id,
                Receipt.user_id == user_id,
                Receipt.status == "confirmed",
            )
            .group_by(ReceiptItem.normalized_name)
            .order_by(func.count(ReceiptItem.id).desc(), ReceiptItem.normalized_name.asc())
            .limit(limit)
        )
        rows = (await self._session.execute(stmt)).all()
        return [(row.normalized_name, int(row.cnt)) for row in rows]

    async def find_recent_prices(
        self,
        user_id: uuid.UUID,
        *,
        query_text: str,
        query_embedding: list[float] | None = None,
        limit: int = 5,
        max_distance: float = 0.45,
    ) -> list[dict[str, object]]:
        """Find the user's recent confirmed purchase prices for a product (vector + ILIKE)."""
        base_filter = (
            ReceiptItem.user_id == user_id,
            Receipt.user_id == user_id,
            Receipt.status == "confirmed",
        )

        if query_embedding is not None:
            dist_col = ReceiptItem.embedding.cosine_distance(query_embedding).label("distance")
            stmt = (
                select(
                    ReceiptItem.normalized_name,
                    Receipt.store_normalized,
                    ReceiptItem.total_price,
                    ReceiptItem.unit_price,
                    ReceiptItem.quantity,
                    ReceiptItem.unit,
                    Receipt.purchased_at,
                    dist_col,
                )
                .join(Receipt, ReceiptItem.receipt_id == Receipt.id)
                .where(*base_filter, ReceiptItem.embedding.is_not(None), dist_col <= max_distance)
                .order_by(dist_col.asc(), Receipt.purchased_at.desc())
                .limit(limit)
            )
            rows = (await self._session.execute(stmt)).all()
            if rows:
                return [
                    {
                        "normalized_name": r.normalized_name,
                        "store": r.store_normalized,
                        "total_price": str(r.total_price),
                        "unit_price": str(r.unit_price) if r.unit_price is not None else None,
                        "quantity": str(r.quantity),
                        "unit": r.unit,
                        "purchased_at": r.purchased_at.date().isoformat(),
                    }
                    for r in rows
                ]

        pattern = f"%{query_text.strip()}%"
        fallback_stmt = (
            select(
                ReceiptItem.normalized_name,
                Receipt.store_normalized,
                ReceiptItem.total_price,
                ReceiptItem.unit_price,
                ReceiptItem.quantity,
                ReceiptItem.unit,
                Receipt.purchased_at,
            )
            .join(Receipt, ReceiptItem.receipt_id == Receipt.id)
            .where(
                *base_filter,
                or_(
                    ReceiptItem.normalized_name.ilike(pattern),
                    ReceiptItem.raw_name.ilike(pattern),
                ),
            )
            .order_by(Receipt.purchased_at.desc())
            .limit(limit)
        )
        rows = (await self._session.execute(fallback_stmt)).all()
        return [
            {
                "normalized_name": r.normalized_name,
                "store": r.store_normalized,
                "total_price": str(r.total_price),
                "unit_price": str(r.unit_price) if r.unit_price is not None else None,
                "quantity": str(r.quantity),
                "unit": r.unit,
                "purchased_at": r.purchased_at.date().isoformat(),
            }
            for r in rows
        ]
