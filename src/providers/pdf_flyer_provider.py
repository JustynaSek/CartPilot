"""PDF flyer provider — renders PDF pages in RAM via `pypdfium2` and parses them with Vision LLM."""

import asyncio
import io
from collections.abc import Awaitable, Callable, Sequence
from datetime import date, timedelta

import pypdfium2 as pdfium
from pydantic_ai.agent import AgentRunResult

from src.agents.flyer_vision import extract_flyer_page
from src.core.models_registry import ModelRef
from src.domain.offer_utils import (
    ResolvedOffer,
    normalize_store_format,
    normalize_store_name,
    resolve_offer,
)
from src.domain.schemas import FlyerPageExtraction
from src.providers.base import FlyerIngestionSummary

PageCallRunner = Callable[
    [Callable[[], Awaitable[AgentRunResult[FlyerPageExtraction]]]],
    Awaitable[AgentRunResult[FlyerPageExtraction]],
]


def render_pdf_pages_to_jpeg(
    pdf_bytes: bytes,
    *,
    dpi: int = 150,
    page_numbers: Sequence[int] | None = None,
    max_pages: int | None = None,
    jpeg_quality: int = 85,
) -> list[tuple[int, bytes]]:
    """Render selected PDF pages to JPEG bytes strictly in memory (1-based page numbers).

    CPU-bound — run via `asyncio.to_thread(...)` from async code so the event loop stays free.
    """
    scale = dpi / 72.0
    doc = pdfium.PdfDocument(pdf_bytes)
    try:
        total_pages = len(doc)
        if page_numbers is not None:
            indices = [p - 1 for p in page_numbers if 1 <= p <= total_pages]
        else:
            limit = min(total_pages, max_pages) if max_pages is not None else total_pages
            indices = list(range(limit))

        rendered: list[tuple[int, bytes]] = []
        for idx in indices:
            page = doc[idx]
            try:
                bitmap = page.render(scale=scale)
                pil_img = bitmap.to_pil().convert("RGB")
                buf = io.BytesIO()
                pil_img.save(buf, format="JPEG", quality=jpeg_quality, optimize=True)
                rendered.append((idx + 1, buf.getvalue()))
            finally:
                page.close()
        return rendered
    finally:
        doc.close()


async def _direct_runner(
    call: Callable[[], Awaitable[AgentRunResult[FlyerPageExtraction]]],
) -> AgentRunResult[FlyerPageExtraction]:
    return await call()


async def _extract_offers_from_pages(
    *,
    pages: list[tuple[int, bytes]],
    store_name: str,
    store_format: str = "",
    reference_date: date,
    max_concurrency: int,
    model: ModelRef | None,
    runner: PageCallRunner,
    media_type: str = "image/jpeg",
    default_valid_from: date | None = None,
    default_valid_to: date | None = None,
) -> FlyerIngestionSummary:
    """Shared Vision extraction pipeline over `(page_num, image_bytes)` pairs."""
    if not pages:
        return FlyerIngestionSummary(store_name=store_name, pages_processed=0)

    fallback_from = default_valid_from or reference_date
    fallback_to = default_valid_to or (reference_date + timedelta(days=6))

    # Process the first page first to discover cover-level validity dates.
    first_page_num, first_bytes = pages[0]
    first_res = await runner(
        lambda: extract_flyer_page(
            first_bytes,
            store_name=store_name,
            page_number=first_page_num,
            reference_year=reference_date.year,
            default_valid_from=default_valid_from,
            default_valid_to=default_valid_to,
            media_type=media_type,
            model=model,
        )
    )
    cover_from = first_res.output.page_valid_from or fallback_from
    cover_to = first_res.output.page_valid_to or fallback_to

    page_extractions: list[FlyerPageExtraction] = [first_res.output]

    # Process remaining pages with bounded concurrency (`asyncio.Semaphore`).
    if len(pages) > 1:
        semaphore = asyncio.Semaphore(max(1, max_concurrency))

        async def _parse_one(page_num: int, img_bytes: bytes) -> FlyerPageExtraction:
            async with semaphore:
                res = await runner(
                    lambda: extract_flyer_page(
                        img_bytes,
                        store_name=store_name,
                        page_number=page_num,
                        reference_year=reference_date.year,
                        default_valid_from=cover_from,
                        default_valid_to=cover_to,
                        media_type=media_type,
                        model=model,
                    )
                )
                return res.output

        rest = await asyncio.gather(
            *(_parse_one(p_num, p_bytes) for p_num, p_bytes in pages[1:])
        )
        page_extractions.extend(rest)

    # Deduplicate across pages by `source_hash`.
    unique_offers: dict[str, ResolvedOffer] = {}
    skipped_non_grocery = 0

    for page_out in page_extractions:
        if page_out.is_non_grocery_page and not page_out.offers:
            skipped_non_grocery += 1
            continue
        page_from = page_out.page_valid_from or cover_from
        page_to = page_out.page_valid_to or cover_to
        for raw_offer in page_out.offers:
            resolved = resolve_offer(
                raw_offer,
                store_name=store_name,
                store_format=store_format,
                default_valid_from=page_from,
                default_valid_to=page_to,
            )
            unique_offers[resolved.source_hash] = resolved

    return FlyerIngestionSummary(
        store_name=store_name,
        pages_processed=len(pages),
        pages_skipped_non_grocery=skipped_non_grocery,
        offers=list(unique_offers.values()),
        valid_from=cover_from,
        valid_to=cover_to,
    )


class PdfFlyerVisionProvider:
    """`OfferProvider` that turns a PDF flyer into deduplicated `ResolvedOffer` items."""

    def __init__(
        self,
        *,
        pdf_bytes: bytes,
        store_name: str,
        store_format: str = "",
        reference_date: date | None = None,
        default_valid_from: date | None = None,
        default_valid_to: date | None = None,
        dpi: int = 150,
        max_pages: int | None = None,
        page_numbers: Sequence[int] | None = None,
        max_concurrency: int = 3,
        model: ModelRef | None = None,
        page_runner: PageCallRunner | None = None,
    ) -> None:
        self._pdf_bytes = pdf_bytes
        self._store_name = normalize_store_name(store_name)
        self._store_format = normalize_store_format(store_format)
        self._reference_date = reference_date or date.today()
        self._default_valid_from = default_valid_from
        self._default_valid_to = default_valid_to
        self._dpi = dpi
        self._max_pages = max_pages
        self._page_numbers = page_numbers
        self._max_concurrency = max(1, max_concurrency)
        self._model = model
        self._runner = page_runner or _direct_runner

    async def fetch_offers(self) -> FlyerIngestionSummary:
        pages = await asyncio.to_thread(
            render_pdf_pages_to_jpeg,
            self._pdf_bytes,
            dpi=self._dpi,
            page_numbers=self._page_numbers,
            max_pages=self._max_pages,
        )
        return await _extract_offers_from_pages(
            pages=pages,
            store_name=self._store_name,
            store_format=self._store_format,
            reference_date=self._reference_date,
            max_concurrency=self._max_concurrency,
            model=self._model,
            runner=self._runner,
            media_type="image/jpeg",
            default_valid_from=self._default_valid_from,
            default_valid_to=self._default_valid_to,
        )


class ImagePagesFlyerVisionProvider:
    """`OfferProvider` for flyers fetched as individual page images (e.g. Aldi, Biedronka)."""

    def __init__(
        self,
        *,
        pages: Sequence[tuple[int, bytes]],
        store_name: str,
        store_format: str = "",
        reference_date: date | None = None,
        default_valid_from: date | None = None,
        default_valid_to: date | None = None,
        max_concurrency: int = 3,
        model: ModelRef | None = None,
        page_runner: PageCallRunner | None = None,
        media_type: str = "image/jpeg",
    ) -> None:
        self._pages = list(pages)
        self._store_name = normalize_store_name(store_name)
        self._store_format = normalize_store_format(store_format)
        self._reference_date = reference_date or date.today()
        self._default_valid_from = default_valid_from
        self._default_valid_to = default_valid_to
        self._max_concurrency = max(1, max_concurrency)
        self._model = model
        self._runner = page_runner or _direct_runner
        self._media_type = media_type

    async def fetch_offers(self) -> FlyerIngestionSummary:
        return await _extract_offers_from_pages(
            pages=self._pages,
            store_name=self._store_name,
            store_format=self._store_format,
            reference_date=self._reference_date,
            max_concurrency=self._max_concurrency,
            model=self._model,
            runner=self._runner,
            media_type=self._media_type,
            default_valid_from=self._default_valid_from,
            default_valid_to=self._default_valid_to,
        )
