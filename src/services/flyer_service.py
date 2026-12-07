"""Flyer ingestion service — orchestrates PDF Vision extraction, telemetry, embeddings & upsert."""

import asyncio
import uuid
from collections.abc import Awaitable, Callable, Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict
from pydantic_ai.agent import AgentRunResult
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import Settings, get_settings
from src.core.models_registry import ModelRef, resolve_model
from src.db.repositories import (
    AgentRunRepository,
    OfferRepository,
    PriceBenchmarkRepository,
    PriceObservation,
    StoreFreshness,
)
from src.domain.schemas import FlyerPageExtraction
from src.providers.base import FlyerIngestionSummary
from src.providers.fetchers import FETCHERS
from src.providers.pdf_flyer_provider import (
    ImagePagesFlyerVisionProvider,
    PageCallRunner,
    PdfFlyerVisionProvider,
)
from src.services.embeddings import EmbeddingService
from src.services.telemetry import run_tracked_agent

_EMBED_BATCH_SIZE = 50


class FlyerPersistResult(BaseModel):
    """Summary returned to CLI / Telegram after ingesting a flyer PDF."""

    model_config = ConfigDict(frozen=True)

    store_name: str
    pages_processed: int
    pages_skipped_non_grocery: int
    offers_saved: int
    valid_from: date | None
    valid_to: date | None


class _SerializedRunRepo:
    """Serialize `AsyncSession` writes when multiple flyer pages finish concurrently."""

    def __init__(self, repo: AgentRunRepository) -> None:
        self._repo = repo
        self._lock = asyncio.Lock()

    async def create(self, **kwargs: Any) -> Any:
        async with self._lock:
            return await self._repo.create(**kwargs)


class FlyerService:
    """Ingests supermarket PDF flyers into the shared `offers` table with `pgvector` embeddings."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        settings: Settings | None = None,
        embedding_service: EmbeddingService | None = None,
        flyer_model: ModelRef | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._offers = OfferRepository(session)
        self._benchmarks = PriceBenchmarkRepository(session)
        self._agent_runs = AgentRunRepository(session)
        self._embeddings = embedding_service or EmbeddingService(self._settings)
        self._flyer_model = flyer_model

    def _build_tracked_runner(
        self,
        *,
        model: ModelRef,
        user_id: uuid.UUID | None,
        trigger_type: str,
    ) -> PageCallRunner:
        safe_run_repo = _SerializedRunRepo(self._agent_runs)

        async def _tracked_page_call(
            call: Callable[[], Awaitable[AgentRunResult[FlyerPageExtraction]]],
        ) -> AgentRunResult[FlyerPageExtraction]:
            return await run_tracked_agent(
                repo=safe_run_repo,  # type: ignore[arg-type]
                user_id=user_id,
                trigger_type=trigger_type,
                agent_name="flyer_vision",
                model=model,
                call=call,
            )

        return _tracked_page_call

    async def _persist_summary(self, summary: FlyerIngestionSummary) -> FlyerPersistResult:
        vectors: list[list[float] | None] = []
        # Embed both normalized_name and product_name so vector search matches generic terms
        # ("napój gazowany") as well as specific brands/variants ("Mirinda", "bez laktozy").
        embed_inputs = [
            f"{offer.normalized_name} — {offer.product_name}" for offer in summary.offers
        ]
        for start in range(0, len(embed_inputs), _EMBED_BATCH_SIZE):
            chunk = embed_inputs[start : start + _EMBED_BATCH_SIZE]
            vectors.extend(await self._embeddings.embed_texts(chunk))

        saved_count = await self._offers.upsert_offers(summary.offers, vectors)

        # Roll flyer prices into the permanent anonymized `price_benchmarks` table so we can
        # safely purge expired `offers` rows after 3 days without losing price history.
        observations: list[PriceObservation] = []
        for offer, vector in zip(summary.offers, vectors, strict=True):
            if (
                offer.unit_price_normalized is not None
                and offer.unit_price_normalized > Decimal("0")
            ):
                eff_price = offer.unit_price_normalized
                eff_unit = offer.unit
            elif offer.promo_price is not None and offer.promo_price > Decimal("0"):
                eff_price = offer.promo_price
                eff_unit = "szt"
            else:
                continue
            observations.append(
                PriceObservation(
                    normalized_name=offer.normalized_name,
                    store_name=offer.store_name,
                    store_format=offer.store_format,
                    source_type="flyer",
                    unit=eff_unit,
                    price=eff_price,
                    observed_at=offer.valid_from,
                    embedding=vector,
                )
            )
        await self._benchmarks.record_observations(observations)

        return FlyerPersistResult(
            store_name=summary.store_name,
            pages_processed=summary.pages_processed,
            pages_skipped_non_grocery=summary.pages_skipped_non_grocery,
            offers_saved=saved_count,
            valid_from=summary.valid_from,
            valid_to=summary.valid_to,
        )

    async def ingest_pdf(
        self,
        *,
        pdf_bytes: bytes,
        store_name: str,
        store_format: str = "",
        user_id: uuid.UUID | None = None,
        trigger_type: str = "cli_flyer",
        reference_date: date | None = None,
        default_valid_from: date | None = None,
        default_valid_to: date | None = None,
        dpi: int = 150,
        max_pages: int | None = None,
        page_numbers: Sequence[int] | None = None,
        max_concurrency: int = 3,
    ) -> FlyerPersistResult:
        """Render, parse, embed, and upsert all grocery offers from a PDF flyer."""
        model = resolve_model(self._flyer_model, tier="flyer", settings=self._settings)
        runner = self._build_tracked_runner(
            model=model, user_id=user_id, trigger_type=trigger_type
        )
        provider = PdfFlyerVisionProvider(
            pdf_bytes=pdf_bytes,
            store_name=store_name,
            store_format=store_format,
            reference_date=reference_date,
            default_valid_from=default_valid_from,
            default_valid_to=default_valid_to,
            dpi=dpi,
            max_pages=max_pages,
            page_numbers=page_numbers,
            max_concurrency=max_concurrency,
            model=model,
            page_runner=runner,
        )
        summary = await provider.fetch_offers()
        return await self._persist_summary(summary)

    async def ingest_page_images(
        self,
        *,
        pages: Sequence[tuple[int, bytes]],
        store_name: str,
        store_format: str = "",
        user_id: uuid.UUID | None = None,
        trigger_type: str = "auto_flyer",
        reference_date: date | None = None,
        default_valid_from: date | None = None,
        default_valid_to: date | None = None,
        max_concurrency: int = 3,
        media_type: str = "image/jpeg",
    ) -> FlyerPersistResult:
        """Parse, embed, and upsert all grocery offers from pre-rendered page images."""
        model = resolve_model(self._flyer_model, tier="flyer", settings=self._settings)
        runner = self._build_tracked_runner(
            model=model, user_id=user_id, trigger_type=trigger_type
        )
        provider = ImagePagesFlyerVisionProvider(
            pages=pages,
            store_name=store_name,
            store_format=store_format,
            reference_date=reference_date,
            default_valid_from=default_valid_from,
            default_valid_to=default_valid_to,
            max_concurrency=max_concurrency,
            model=model,
            page_runner=runner,
            media_type=media_type,
        )
        summary = await provider.fetch_offers()
        return await self._persist_summary(summary)

    async def get_store_freshness(
        self,
        monitored_stores: Sequence[str] | None = None,
        *,
        on_date: date | None = None,
    ) -> list[StoreFreshness]:
        """Return active offer counts and expiry dates for all monitored stores."""
        stores = list(monitored_stores) if monitored_stores is not None else sorted(FETCHERS)
        return await self._offers.get_store_freshness(stores, on_date=on_date)
