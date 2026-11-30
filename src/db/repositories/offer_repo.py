"""Promotional offers repository (`offers` table — shared across all users)."""

from collections.abc import Sequence
from datetime import date

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Offer
from src.domain.offer_utils import ResolvedOffer


class OfferRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def upsert_offers(
        self,
        offers: Sequence[ResolvedOffer],
        embeddings: Sequence[list[float] | None] | None = None,
    ) -> int:
        """Idempotently insert or update offers keyed by `source_hash`."""
        if not offers:
            return 0

        vectors = list(embeddings) if embeddings is not None else [None] * len(offers)
        rows = [
            {
                "store_name": offer.store_name,
                "product_name": offer.product_name,
                "normalized_name": offer.normalized_name,
                "category": offer.category,
                "promo_price": offer.promo_price,
                "regular_price": offer.regular_price,
                "unit_price_normalized": offer.unit_price_normalized,
                "unit": offer.unit,
                "conditions": offer.conditions,
                "valid_from": offer.valid_from,
                "valid_to": offer.valid_to,
                "source_hash": offer.source_hash,
                "embedding": vector,
            }
            for offer, vector in zip(offers, vectors, strict=True)
        ]

        stmt = pg_insert(Offer).values(rows)
        stmt = stmt.on_conflict_do_update(
            index_elements=[Offer.source_hash],
            set_={
                "product_name": stmt.excluded.product_name,
                "category": stmt.excluded.category,
                "regular_price": stmt.excluded.regular_price,
                "unit_price_normalized": stmt.excluded.unit_price_normalized,
                "unit": stmt.excluded.unit,
                "embedding": stmt.excluded.embedding,
            },
        )
        await self._session.execute(stmt)
        await self._session.flush()
        return len(rows)

    async def list_active(
        self,
        *,
        store_names: Sequence[str] | None = None,
        on_date: date | None = None,
    ) -> list[Offer]:
        """List offers active on `on_date` (defaults to today), optionally filtered by stores."""
        target_day = on_date or date.today()
        stmt = (
            select(Offer)
            .where(Offer.valid_from <= target_day, Offer.valid_to >= target_day)
            .order_by(Offer.store_name.asc(), Offer.promo_price.asc())
        )
        if store_names:
            stmt = stmt.where(Offer.store_name.in_(list(store_names)))
        return list(await self._session.scalars(stmt))
