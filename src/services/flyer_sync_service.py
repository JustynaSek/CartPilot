"""Automated flyer sync service — discovers, deduplicates, downloads, and ingests flyers."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import date
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import Settings, get_settings
from src.core.models_registry import ModelRef
from src.db.repositories import IngestedFlyerRepository
from src.providers.fetchers import (
    DEFAULT_FETCH_HEADERS,
    DiscoveredFlyer,
    FlyerFetcher,
    download_flyer_payload,
    get_fetchers,
)
from src.services.embeddings import EmbeddingService
from src.services.flyer_service import FlyerPersistResult, FlyerService

logger = logging.getLogger(__name__)

FlyerSyncStatus = Literal[
    "ingested",
    "would_ingest",
    "skipped_already_ingested",
    "skipped_non_grocery",
    "skipped_expired",
    "skipped_budget_limit",
    "error",
]


class FlyerSyncItemResult(BaseModel):
    """Outcome for a single discovered flyer during a sync run."""

    model_config = ConfigDict(frozen=True)

    store_name: str
    title: str
    kind: Literal["pdf", "images"]
    flyer_hash: str
    status: FlyerSyncStatus
    valid_from: date | None = None
    valid_to: date | None = None
    pages_processed: int = 0
    offers_saved: int = 0
    error_message: str | None = None


class FlyerSyncReport(BaseModel):
    """Aggregated report across all stores processed in a sync run."""

    model_config = ConfigDict(frozen=True)

    dry_run: bool
    items: list[FlyerSyncItemResult] = Field(default_factory=list)
    store_errors: dict[str, str] = Field(default_factory=dict)

    @property
    def total_ingested(self) -> int:
        return sum(1 for i in self.items if i.status == "ingested")

    @property
    def total_would_ingest(self) -> int:
        return sum(1 for i in self.items if i.status == "would_ingest")

    @property
    def total_offers_saved(self) -> int:
        return sum(i.offers_saved for i in self.items)


class FlyerSyncService:
    """Coordinates store fetchers, DB deduplication (`ingested_flyers`), and `FlyerService`."""

    def __init__(
        self,
        session: AsyncSession | None,
        *,
        settings: Settings | None = None,
        embedding_service: EmbeddingService | None = None,
        flyer_model: ModelRef | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._session = session
        self._settings = settings or get_settings()
        self._ingested = IngestedFlyerRepository(session) if session is not None else None
        self._flyer_service = (
            FlyerService(
                session,
                settings=self._settings,
                embedding_service=embedding_service,
                flyer_model=flyer_model,
            )
            if session is not None
            else None
        )
        self._external_client = http_client

    async def sync_stores(
        self,
        *,
        store_names: list[str] | None = None,
        fetchers: Sequence[FlyerFetcher] | None = None,
        dry_run: bool = False,
        include_non_grocery: bool = False,
        max_pages: int | None = None,
        max_total_pages: int | None = None,
        max_flyers_per_store: int | None = None,
        dpi: int = 150,
        max_concurrency: int = 3,
        today: date | None = None,
    ) -> FlyerSyncReport:
        """Discover and (unless `dry_run=True`) ingest new flyers for the requested stores."""
        active_fetchers = list(fetchers) if fetchers is not None else get_fetchers(store_names)
        ref_today = today or date.today()
        items: list[FlyerSyncItemResult] = []
        store_errors: dict[str, str] = {}

        if self._external_client is not None:
            return await self._run_with_client(
                self._external_client,
                active_fetchers=active_fetchers,
                dry_run=dry_run,
                include_non_grocery=include_non_grocery,
                max_pages=max_pages,
                max_total_pages=max_total_pages,
                max_flyers_per_store=max_flyers_per_store,
                dpi=dpi,
                max_concurrency=max_concurrency,
                ref_today=ref_today,
                items=items,
                store_errors=store_errors,
            )

        async with httpx.AsyncClient(headers=DEFAULT_FETCH_HEADERS, timeout=30.0) as client:
            return await self._run_with_client(
                client,
                active_fetchers=active_fetchers,
                dry_run=dry_run,
                include_non_grocery=include_non_grocery,
                max_pages=max_pages,
                max_total_pages=max_total_pages,
                max_flyers_per_store=max_flyers_per_store,
                dpi=dpi,
                max_concurrency=max_concurrency,
                ref_today=ref_today,
                items=items,
                store_errors=store_errors,
            )

    async def _run_with_client(
        self,
        client: httpx.AsyncClient,
        *,
        active_fetchers: list[FlyerFetcher],
        dry_run: bool,
        include_non_grocery: bool,
        max_pages: int | None,
        max_total_pages: int | None,
        max_flyers_per_store: int | None,
        dpi: int,
        max_concurrency: int,
        ref_today: date,
        items: list[FlyerSyncItemResult],
        store_errors: dict[str, str],
    ) -> FlyerSyncReport:
        total_pages_used = 0
        for fetcher in active_fetchers:
            try:
                discovered = await fetcher.discover(client)
            except Exception as exc:
                logger.exception("Discovery failed for store=%s", fetcher.store_name)
                store_errors[fetcher.store_name] = f"{type(exc).__name__}: {exc}"
                continue

            existing_hashes: set[str] = set()
            if self._ingested is not None and discovered:
                existing_hashes = await self._ingested.get_existing_hashes(
                    [f.flyer_hash for f in discovered]
                )

            ingested_for_store = 0
            for flyer in discovered:
                if flyer.valid_to is not None and flyer.valid_to < ref_today:
                    items.append(self._make_item(flyer, "skipped_expired"))
                    continue

                if flyer.is_likely_non_grocery and not include_non_grocery:
                    items.append(self._make_item(flyer, "skipped_non_grocery"))
                    continue

                if flyer.flyer_hash in existing_hashes:
                    items.append(self._make_item(flyer, "skipped_already_ingested"))
                    continue

                if (
                    max_flyers_per_store is not None
                    and ingested_for_store >= max_flyers_per_store
                ):
                    break

                if dry_run:
                    items.append(self._make_item(flyer, "would_ingest"))
                    ingested_for_store += 1
                    continue

                if self._flyer_service is None or self._ingested is None or self._session is None:
                    raise RuntimeError("Database session is required when dry_run=False.")

                if max_total_pages is not None and total_pages_used >= max_total_pages:
                    items.append(self._make_item(flyer, "skipped_budget_limit"))
                    continue

                effective_max_pages = max_pages
                if max_total_pages is not None:
                    remaining = max_total_pages - total_pages_used
                    effective_max_pages = (
                        min(max_pages, remaining) if max_pages is not None else remaining
                    )

                try:
                    result = await self._ingest_one(
                        client,
                        flyer,
                        dpi=dpi,
                        max_pages=effective_max_pages,
                        max_concurrency=max_concurrency,
                        ref_today=ref_today,
                    )
                    total_pages_used += result.pages_processed
                    await self._ingested.record(
                        store_name=flyer.store_name,
                        flyer_hash=flyer.flyer_hash,
                        title=flyer.title,
                        source_url=flyer.source_url,
                        valid_from=result.valid_from or flyer.valid_from,
                        valid_to=result.valid_to or flyer.valid_to,
                        pages_processed=result.pages_processed,
                        offers_saved=result.offers_saved,
                    )
                    await self._session.commit()
                    items.append(
                        FlyerSyncItemResult(
                            store_name=flyer.store_name,
                            title=flyer.title,
                            kind=flyer.kind,
                            flyer_hash=flyer.flyer_hash,
                            status="ingested",
                            valid_from=result.valid_from or flyer.valid_from,
                            valid_to=result.valid_to or flyer.valid_to,
                            pages_processed=result.pages_processed,
                            offers_saved=result.offers_saved,
                        )
                    )
                    ingested_for_store += 1
                except Exception as exc:
                    await self._session.rollback()
                    logger.exception(
                        "Failed ingesting flyer store=%s title=%r",
                        flyer.store_name,
                        flyer.title,
                    )
                    items.append(
                        FlyerSyncItemResult(
                            store_name=flyer.store_name,
                            title=flyer.title,
                            kind=flyer.kind,
                            flyer_hash=flyer.flyer_hash,
                            status="error",
                            valid_from=flyer.valid_from,
                            valid_to=flyer.valid_to,
                            error_message=f"{type(exc).__name__}: {exc}",
                        )
                    )

        return FlyerSyncReport(dry_run=dry_run, items=items, store_errors=store_errors)

    async def _ingest_one(
        self,
        client: httpx.AsyncClient,
        flyer: DiscoveredFlyer,
        *,
        dpi: int,
        max_pages: int | None,
        max_concurrency: int,
        ref_today: date,
    ) -> FlyerPersistResult:
        assert self._flyer_service is not None
        payload = await download_flyer_payload(client, flyer, max_pages=max_pages)
        if flyer.kind == "pdf":
            assert payload.pdf_bytes is not None
            return await self._flyer_service.ingest_pdf(
                pdf_bytes=payload.pdf_bytes,
                store_name=flyer.store_name,
                store_format=flyer.store_format,
                trigger_type="auto_flyer",
                reference_date=ref_today,
                default_valid_from=flyer.valid_from,
                default_valid_to=flyer.valid_to,
                dpi=dpi,
                max_pages=max_pages,
                max_concurrency=max_concurrency,
            )
        return await self._flyer_service.ingest_page_images(
            pages=payload.page_images,
            store_name=flyer.store_name,
            store_format=flyer.store_format,
            trigger_type="auto_flyer",
            reference_date=ref_today,
            default_valid_from=flyer.valid_from,
            default_valid_to=flyer.valid_to,
            max_concurrency=max_concurrency,
        )

    @staticmethod
    def _make_item(flyer: DiscoveredFlyer, status: FlyerSyncStatus) -> FlyerSyncItemResult:
        pages_hint = len(flyer.page_image_urls) if flyer.kind == "images" else 0
        return FlyerSyncItemResult(
            store_name=flyer.store_name,
            title=flyer.title,
            kind=flyer.kind,
            flyer_hash=flyer.flyer_hash,
            status=status,
            valid_from=flyer.valid_from,
            valid_to=flyer.valid_to,
            pages_processed=pages_hint,
        )
