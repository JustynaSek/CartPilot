"""Promotional offers repository (`offers` table — shared across all users)."""

from collections.abc import Sequence
from datetime import date, timedelta

from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Offer
from src.domain.offer_utils import ResolvedOffer


class StoreFreshness(BaseModel):
    """Summary of active promotional offers for a single monitored supermarket chain."""

    model_config = ConfigDict(frozen=True)

    store_name: str
    active_offers: int = 0
    latest_valid_to: date | None = None

    @property
    def is_stale(self) -> bool:
        return self.active_offers == 0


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
                "store_format": offer.store_format,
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
                "store_format": stmt.excluded.store_format,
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

    async def get_store_freshness(
        self,
        monitored_stores: Sequence[str],
        *,
        on_date: date | None = None,
    ) -> list[StoreFreshness]:
        """Return active offer count and latest `valid_to` for each monitored store."""
        target_day = on_date or date.today()
        stmt = (
            select(
                Offer.store_name,
                func.count(Offer.id).label("active_offers"),
                func.max(Offer.valid_to).label("latest_valid_to"),
            )
            .where(Offer.valid_to >= target_day)
            .group_by(Offer.store_name)
        )
        rows = (await self._session.execute(stmt)).all()
        by_store = {
            row.store_name: StoreFreshness(
                store_name=row.store_name,
                active_offers=int(row.active_offers),
                latest_valid_to=row.latest_valid_to,
            )
            for row in rows
        }
        return [
            by_store.get(store, StoreFreshness(store_name=store))
            for store in monitored_stores
        ]
