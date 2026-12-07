"""Shared, anonymized price benchmark repository (`price_benchmarks` table).

Zero `user_id` column: stores only aggregated `min/max/avg/last` price statistics per
`(normalized_name, store_name, source_type, unit)` updated incrementally in O(1).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import PriceBenchmark

PriceBenchmarkSource = Literal["receipt", "flyer"]


class PriceObservation(BaseModel):
    """Single anonymized price observation ready to be rolled into `price_benchmarks`."""

    model_config = ConfigDict(frozen=True)

    normalized_name: str
    store_name: str
    store_format: str = ""
    source_type: PriceBenchmarkSource
    unit: str = "szt"
    price: Decimal
    observed_at: date
    embedding: list[float] | None = None


class PriceBenchmarkHit(BaseModel):
    """Aggregated price statistics returned to the Shopping Advisor."""

    model_config = ConfigDict(frozen=True)

    normalized_name: str
    store_name: str
    store_format: str = ""
    source_type: PriceBenchmarkSource
    unit: str
    min_price: Decimal
    avg_price: Decimal
    max_price: Decimal
    last_price: Decimal
    sample_count: int
    last_seen_at: date


def _aggregate_batch(
    observations: Sequence[PriceObservation],
) -> list[dict[str, object]]:
    """Pre-aggregate duplicate keys inside one batch so PostgreSQL `ON CONFLICT` never collides."""
    grouped: dict[tuple[str, str, str, str, str], dict[str, object]] = {}

    for obs in observations:
        norm = obs.normalized_name.strip().lower()[:160]
        store = obs.store_name.strip().lower()[:80]
        fmt = (obs.store_format or "").strip().lower()[:40]
        unit = (obs.unit or "szt").strip().lower()[:20]
        price = obs.price.quantize(Decimal("0.01"))
        if not norm or not store or price <= Decimal("0"):
            continue

        key = (norm, store, fmt, obs.source_type, unit)
        existing = grouped.get(key)
        if existing is None:
            grouped[key] = {
                "normalized_name": norm,
                "store_name": store,
                "store_format": fmt,
                "source_type": obs.source_type,
                "unit": unit,
                "min_price": price,
                "max_price": price,
                "price_sum": price,
                "sample_count": 1,
                "last_price": price,
                "last_seen_at": obs.observed_at,
                "embedding": obs.embedding,
            }
        else:
            existing["min_price"] = min(existing["min_price"], price)  # type: ignore[type-var]
            existing["max_price"] = max(existing["max_price"], price)  # type: ignore[type-var]
            existing["price_sum"] = existing["price_sum"] + price  # type: ignore[operator]
            existing["sample_count"] = int(existing["sample_count"]) + 1  # type: ignore[arg-type]
            if obs.observed_at >= existing["last_seen_at"]:  # type: ignore[operator]
                existing["last_seen_at"] = obs.observed_at
                existing["last_price"] = price
                if obs.embedding is not None:
                    existing["embedding"] = obs.embedding
            elif existing["embedding"] is None and obs.embedding is not None:
                existing["embedding"] = obs.embedding

    return list(grouped.values())


class PriceBenchmarkRepository:
    """Async SQLAlchemy 2.0 repository for incremental price rollups and vector search."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def record_observations(self, observations: Sequence[PriceObservation]) -> int:
        """Incrementally roll a batch of observations into `price_benchmarks` in O(1) per key."""
        rows = _aggregate_batch(observations)
        if not rows:
            return 0

        stmt = pg_insert(PriceBenchmark).values(rows)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_price_benchmarks_key",
            set_={
                "min_price": func.least(PriceBenchmark.min_price, stmt.excluded.min_price),
                "max_price": func.greatest(PriceBenchmark.max_price, stmt.excluded.max_price),
                "price_sum": PriceBenchmark.price_sum + stmt.excluded.price_sum,
                "sample_count": PriceBenchmark.sample_count + stmt.excluded.sample_count,
                "last_price": stmt.excluded.last_price,
                "last_seen_at": func.greatest(
                    PriceBenchmark.last_seen_at, stmt.excluded.last_seen_at
                ),
                "embedding": func.coalesce(stmt.excluded.embedding, PriceBenchmark.embedding),
                "updated_at": func.now(),
            },
        )
        await self._session.execute(stmt)
        await self._session.flush()
        return len(rows)

    async def search_benchmarks(
        self,
        *,
        query_text: str,
        query_embedding: list[float] | None = None,
        limit: int = 8,
        max_distance: float = 0.45,
    ) -> list[PriceBenchmarkHit]:
        """Search shared receipt & flyer price benchmarks via `pgvector` with ILIKE fallback."""
        records: list[PriceBenchmark] = []

        if query_embedding is not None:
            dist_col = PriceBenchmark.embedding.cosine_distance(query_embedding).label("distance")
            stmt = (
                select(PriceBenchmark)
                .where(PriceBenchmark.embedding.is_not(None), dist_col <= max_distance)
                .order_by(dist_col.asc(), PriceBenchmark.sample_count.desc())
                .limit(limit)
            )
            records = list(await self._session.scalars(stmt))

        if not records:
            pattern = f"%{query_text.strip()}%"
            fallback = (
                select(PriceBenchmark)
                .where(PriceBenchmark.normalized_name.ilike(pattern))
                .order_by(PriceBenchmark.sample_count.desc(), PriceBenchmark.last_seen_at.desc())
                .limit(limit)
            )
            records = list(await self._session.scalars(fallback))

        hits: list[PriceBenchmarkHit] = []
        for row in records:
            avg = (row.price_sum / Decimal(max(row.sample_count, 1))).quantize(Decimal("0.01"))
            hits.append(
                PriceBenchmarkHit(
                    normalized_name=row.normalized_name,
                    store_name=row.store_name,
                    store_format=row.store_format,
                    source_type=row.source_type,  # type: ignore[arg-type]
                    unit=row.unit,
                    min_price=row.min_price,
                    avg_price=avg,
                    max_price=row.max_price,
                    last_price=row.last_price,
                    sample_count=row.sample_count,
                    last_seen_at=row.last_seen_at,
                )
            )
        return hits
