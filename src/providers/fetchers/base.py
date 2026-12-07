"""Common types, helpers, and protocol for automated HTTP flyer fetchers."""

from __future__ import annotations

import asyncio
import hashlib
import re
from datetime import date
from typing import Literal, Protocol

import httpx
from pydantic import BaseModel, ConfigDict, Field

from src.providers.pdf_flyer_provider import (
    DEFAULT_MAX_IMAGE_SIDE,
    normalize_image_bytes_to_jpeg,
)

DEFAULT_FETCH_HEADERS: dict[str, str] = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "pl-PL,pl;q=0.9,en;q=0.5",
}

# Keywords in flyer titles / URL slugs that almost always indicate non-grocery catalogs
# (toys, wines, decorations, DIY tools, clothing, furniture) — skipped by default to save tokens.
_NON_GROCERY_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(pat, re.I)
    for pat in (
        r"\bzabaw[ek]",
        r"\bprezenty\b",
        r"\bdekoracj",
        r"\bkarta[-_\s]?win\b",
        r"\balkohol",
        r"\b(?:deli)?barek\b",
        r"\bnon[-_\s]?food\b",
        r"\braport\b",
        r"\bmikolajk",
        r"\bpiwniczk",
        r"\btekstyl",
        r"\bmoda\b",
        r"\bodzie[zż]",
        r"\bnarz[eę]dzi",
        r"\bmeble\b",
        r"\bogr[oó]d\b",
        r"\bhome\b",
        r"\bdom[-_\s]?i[-_\s]?ogr",
        r"\bprzepisy\b",
        r"\be-?book\b",
        r"\bformularz[-_\s]?reklam",
        r"\bregulamin\b",
    )
)


def is_likely_non_grocery(text: str) -> bool:
    """Return True if a flyer title or URL slug looks like a non-grocery thematic catalog."""
    normalized = re.sub(r"[_\-/]+", " ", text)
    return any(p.search(normalized) for p in _NON_GROCERY_PATTERNS)


def compute_flyer_hash(store_name: str, source_key: str) -> str:
    """Stable SHA-256 hash uniquely identifying a discovered flyer for deduplication."""
    raw = f"{store_name.strip().lower()}|{source_key.strip()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class DiscoveredFlyer(BaseModel):
    """Metadata for a single supermarket flyer discovered online (before downloading bytes)."""

    model_config = ConfigDict(frozen=True)

    store_name: str
    store_format: str = ""
    source_key: str
    title: str
    source_url: str
    kind: Literal["pdf", "images"]
    pdf_url: str | None = None
    page_image_urls: list[str] = Field(default_factory=list)
    valid_from: date | None = None
    valid_to: date | None = None
    is_likely_non_grocery: bool = False

    @property
    def flyer_hash(self) -> str:
        return compute_flyer_hash(self.store_name, self.source_key)


class FlyerPayload(BaseModel):
    """Downloaded in-memory flyer content ready for `FlyerService`."""

    model_config = ConfigDict(frozen=True)

    flyer: DiscoveredFlyer
    pdf_bytes: bytes | None = None
    page_images: list[tuple[int, bytes]] = Field(default_factory=list)


class FlyerFetcher(Protocol):
    """Contract implemented by each store's automated HTTP flyer fetcher."""

    store_name: str

    async def discover(self, client: httpx.AsyncClient) -> list[DiscoveredFlyer]: ...


def _to_jpeg_bytes(
    raw: bytes,
    *,
    max_side: int | None = DEFAULT_MAX_IMAGE_SIDE,
    quality: int = 82,
) -> bytes:
    """Normalize and downscale any downloaded image (PNG/WebP/JPEG) into compact JPEG in RAM."""
    return normalize_image_bytes_to_jpeg(raw, max_side=max_side, quality=quality)


async def download_flyer_payload(
    client: httpx.AsyncClient,
    flyer: DiscoveredFlyer,
    *,
    max_pages: int | None = None,
    image_concurrency: int = 4,
    max_image_side: int | None = DEFAULT_MAX_IMAGE_SIDE,
) -> FlyerPayload:
    """Download a discovered flyer strictly into RAM (PDF bytes or normalized JPEG page images)."""
    if flyer.kind == "pdf":
        if not flyer.pdf_url:
            raise ValueError(f"PDF flyer {flyer.title!r} is missing pdf_url")
        resp = await client.get(flyer.pdf_url, follow_redirects=True)
        resp.raise_for_status()
        return FlyerPayload(flyer=flyer, pdf_bytes=resp.content)

    urls = flyer.page_image_urls[:max_pages] if max_pages is not None else flyer.page_image_urls
    if not urls:
        return FlyerPayload(flyer=flyer, page_images=[])

    semaphore = asyncio.Semaphore(max(1, image_concurrency))

    async def _fetch_page(page_num: int, url: str) -> tuple[int, bytes]:
        async with semaphore:
            resp = await client.get(url, follow_redirects=True)
            resp.raise_for_status()
            jpeg = await asyncio.to_thread(_to_jpeg_bytes, resp.content, max_side=max_image_side)
            return page_num, jpeg

    pages = await asyncio.gather(
        *(_fetch_page(idx, url) for idx, url in enumerate(urls, start=1))
    )
    return FlyerPayload(flyer=flyer, page_images=list(pages))
