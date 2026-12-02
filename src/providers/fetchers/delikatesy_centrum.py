"""Delikatesy Centrum automated flyer fetcher (direct PDFs from `static.delikatesy.pl`)."""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

import httpx

from src.providers.fetchers.base import DiscoveredFlyer, is_likely_non_grocery

DELIKATESY_FLYERS_URL = "https://www.delikatesy.pl/gazetki"

_PDF_RE = re.compile(
    r"https://static\.delikatesy\.pl/booklet_pdfs/[^\s\"'<>\\]+\.pdf",
    re.I,
)
_NEXT_DATA_RE = re.compile(
    r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>',
    re.S,
)


def _parse_iso_date(value: object) -> date | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _extract_booklet_meta(obj: Any, out: dict[str, dict[str, Any]]) -> None:
    """Recursively scan `__NEXT_DATA__` for objects containing a `static.delikatesy.pl` PDF URL."""
    if isinstance(obj, dict):
        for val in obj.values():
            if isinstance(val, str) and "booklet_pdfs/" in val and val.endswith(".pdf"):
                out[val] = obj
                break
        for val in obj.values():
            _extract_booklet_meta(val, out)
    elif isinstance(obj, list):
        for item in obj:
            _extract_booklet_meta(item, out)


class DelikatesyCentrumFetcher:
    """Discovers current Delikatesy Centrum PDF booklets from `/gazetki`."""

    store_name = "delikatesy_centrum"

    def __init__(self, listing_url: str = DELIKATESY_FLYERS_URL) -> None:
        self._listing_url = listing_url

    async def discover(self, client: httpx.AsyncClient) -> list[DiscoveredFlyer]:
        resp = await client.get(self._listing_url, follow_redirects=True)
        resp.raise_for_status()

        meta_by_url: dict[str, dict[str, Any]] = {}
        next_match = _NEXT_DATA_RE.search(resp.text)
        if next_match:
            try:
                next_data = json.loads(next_match.group(1))
                _extract_booklet_meta(next_data, meta_by_url)
            except json.JSONDecodeError:
                pass

        pdf_urls = sorted(set(_PDF_RE.findall(resp.text)) | set(meta_by_url.keys()))
        discovered: list[DiscoveredFlyer] = []
        for idx, pdf_url in enumerate(pdf_urls, start=1):
            meta = meta_by_url.get(pdf_url, {})
            title = (
                meta.get("name")
                or meta.get("title")
                or f"Delikatesy Centrum gazetka #{idx}"
            )
            if not isinstance(title, str):
                title = f"Delikatesy Centrum gazetka #{idx}"
            valid_from = _parse_iso_date(meta.get("validFrom") or meta.get("dateFrom"))
            valid_to = _parse_iso_date(meta.get("validTo") or meta.get("dateTo"))

            discovered.append(
                DiscoveredFlyer(
                    store_name=self.store_name,
                    source_key=pdf_url,
                    title=title,
                    source_url=self._listing_url,
                    kind="pdf",
                    pdf_url=pdf_url,
                    valid_from=valid_from,
                    valid_to=valid_to,
                    is_likely_non_grocery=is_likely_non_grocery(title),
                )
            )
        return discovered
