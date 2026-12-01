"""Promotional offers repository (`offers` table — shared across all users)."""

from collections.abc import Sequence
from datetime import date, timedelta

from sqlalchemy import or_, select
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

    async def search_similar(
        self,
        *,
        query_text: str,
        query_embedding: list[float] | None = None,
        on_date: date | None = None,
        lookahead_days: int = 3,
        limit: int = 8,
        max_distance: float = 0.55,
    ) -> list[tuple[Offer, float | None]]:
        """Search active and upcoming offers (up to `lookahead_days` ahead) via `pgvector`."""
        target_day = on_date or date.today()
        latest_start = target_day + timedelta(days=max(lookahead_days, 0))
        active_filter = (Offer.valid_from <= latest_start, Offer.valid_to >= target_day)

        if query_embedding is not None:
            dist_col = Offer.embedding.cosine_distance(query_embedding).label("distance")
            stmt = (
                select(Offer, dist_col)
                .where(*active_filter, Offer.embedding.is_not(None), dist_col <= max_distance)
                .order_by(dist_col.asc(), Offer.promo_price.asc().nullslast())
                .limit(limit)
            )
            rows = (await self._session.execute(stmt)).all()
            if rows:
                return [(row.Offer, float(row.distance)) for row in rows]

        # Text fallback when embeddings are disabled or no vector hit within threshold.
        pattern = f"%{query_text.strip()}%"
        fallback_stmt = (
            select(Offer)
            .where(
                *active_filter,
                or_(
                    Offer.normalized_name.ilike(pattern),
                    Offer.product_name.ilike(pattern),
                    Offer.category.ilike(pattern),
                ),
            )
            .order_by(Offer.promo_price.asc().nullslast())
            .limit(limit)
        )
        offers = list(await self._session.scalars(fallback_stmt))
        return [(offer, None) for offer in offers]
