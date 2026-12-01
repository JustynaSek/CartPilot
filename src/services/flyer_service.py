"""Flyer ingestion service — orchestrates PDF Vision extraction, telemetry, embeddings & upsert."""

import asyncio
import uuid
from collections.abc import Awaitable, Callable, Sequence
from datetime import date
from typing import Any

from pydantic import BaseModel, ConfigDict
from pydantic_ai.agent import AgentRunResult
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import Settings, get_settings
from src.core.models_registry import ModelRef, resolve_model
from src.db.repositories import AgentRunRepository, OfferRepository
from src.domain.schemas import FlyerPageExtraction
from src.providers.pdf_flyer_provider import PdfFlyerVisionProvider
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
        self._agent_runs = AgentRunRepository(session)
        self._embeddings = embedding_service or EmbeddingService(self._settings)
        self._flyer_model = flyer_model

    async def ingest_pdf(
        self,
        *,
        pdf_bytes: bytes,
        store_name: str,
        user_id: uuid.UUID | None = None,
        trigger_type: str = "cli_flyer",
        reference_date: date | None = None,
        dpi: int = 150,
        max_pages: int | None = None,
        page_numbers: Sequence[int] | None = None,
        max_concurrency: int = 3,
    ) -> FlyerPersistResult:
        """Render, parse, embed, and upsert all grocery offers from a PDF flyer."""
        model = resolve_model(self._flyer_model, tier="flyer", settings=self._settings)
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

        provider = PdfFlyerVisionProvider(
            pdf_bytes=pdf_bytes,
            store_name=store_name,
            reference_date=reference_date,
            dpi=dpi,
            max_pages=max_pages,
            page_numbers=page_numbers,
            max_concurrency=max_concurrency,
            model=model,
            page_runner=_tracked_page_call,
        )
        summary = await provider.fetch_offers()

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
        return FlyerPersistResult(
            store_name=summary.store_name,
            pages_processed=summary.pages_processed,
            pages_skipped_non_grocery=summary.pages_skipped_non_grocery,
            offers_saved=saved_count,
            valid_from=summary.valid_from,
            valid_to=summary.valid_to,
        )
