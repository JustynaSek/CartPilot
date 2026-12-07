"""Stokrotka automated flyer fetcher (PDFs served via `/IGETFILE/...` on flyer subpages)."""

from __future__ import annotations

import logging
import re
from urllib.parse import urljoin

import httpx

from src.providers.fetchers.base import DiscoveredFlyer, is_likely_non_grocery

logger = logging.getLogger(__name__)

STOKROTKA_FLYERS_URL = "https://stokrotka.pl/oferta/gazetki-promocyjne/"

_SUBPAGE_RE = re.compile(
    r'href=["\']((?:https?://stokrotka\.pl)?/oferta/gazetki-promocyjne/(?!download-file,)[^"\'#]+\.html)["\']',
    re.I,
)
_IGETFILE_RE = re.compile(r"/IGETFILE/[A-Za-z0-9+/=_-]+")


def detect_stokrotka_format(slug: str) -> str:
    """Detect Stokrotka store format (`express`, `supermarket`, `market`) or `''` (chain-wide)."""
    lowered = slug.strip().lower()
    # Check `supermarket` before `market` because `supermarket` contains `market`.
    if re.search(r"(?:^|[-_])supermarket(?:$|[-_0-9])", lowered):
        return "supermarket"
    if re.search(r"(?:^|[-_])express(?:$|[-_0-9])", lowered):
        return "express"
    if re.search(r"(?:^|[-_])market(?:$|[-_0-9])", lowered):
        return "market"
    return ""


class StokrotkaFetcher:
    """Discovers Stokrotka flyers from `/oferta/gazetki-promocyjne/` and resolves PDF endpoints."""

    store_name = "stokrotka"

    def __init__(self, listing_url: str = STOKROTKA_FLYERS_URL) -> None:
        self._listing_url = listing_url

    async def discover(self, client: httpx.AsyncClient) -> list[DiscoveredFlyer]:
        resp = await client.get(self._listing_url, follow_redirects=True)
        resp.raise_for_status()

        subpages = sorted(
            {urljoin(str(resp.url), m) for m in _SUBPAGE_RE.findall(resp.text)}
        )
        discovered: list[DiscoveredFlyer] = []

        for sub_url in subpages:
            try:
                sub_resp = await client.get(sub_url, follow_redirects=True)
                sub_resp.raise_for_status()
            except Exception as exc:
                logger.warning("Stokrotka subpage fetch failed (%s): %s", sub_url, exc)
                continue

            match = _IGETFILE_RE.search(sub_resp.text)
            if not match:
                continue

            pdf_url = urljoin(str(sub_resp.url), match.group(0))
            slug = sub_url.rsplit("/", maxsplit=1)[-1].removesuffix(".html")
            title = slug.replace("-", " ")

            discovered.append(
                DiscoveredFlyer(
                    store_name=self.store_name,
                    store_format=detect_stokrotka_format(slug),
                    # Use stable subpage URL as source_key because /IGETFILE tokens may rotate.
                    source_key=sub_url,
                    title=title,
                    source_url=sub_url,
                    kind="pdf",
                    pdf_url=pdf_url,
                    is_likely_non_grocery=is_likely_non_grocery(slug),
                )
            )
        return discovered
