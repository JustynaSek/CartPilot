"""Dino automated flyer fetcher (direct PDF links from `marketdino.pl`)."""

from __future__ import annotations

import re
from urllib.parse import unquote

import httpx

from src.providers.fetchers.base import DiscoveredFlyer, is_likely_non_grocery

DINO_FLYERS_URL = "https://marketdino.pl/gazetki/lista/standard"

_PDF_RE = re.compile(
    r"https://api\.marketdino\.pl/media/[^\s\"'<>\\]+\.pdf",
    re.I,
)


class DinoFetcher:
    """Discovers current Dino PDF flyers from the official standard flyer listing."""

    store_name = "dino"

    def __init__(self, listing_url: str = DINO_FLYERS_URL) -> None:
        self._listing_url = listing_url

    async def discover(self, client: httpx.AsyncClient) -> list[DiscoveredFlyer]:
        resp = await client.get(self._listing_url, follow_redirects=True)
        resp.raise_for_status()

        pdf_urls = sorted(set(_PDF_RE.findall(resp.text)))
        discovered: list[DiscoveredFlyer] = []
        for pdf_url in pdf_urls:
            filename = unquote(pdf_url.rsplit("/", maxsplit=1)[-1])
            title = filename.removesuffix(".pdf").replace("_", " ")
            discovered.append(
                DiscoveredFlyer(
                    store_name=self.store_name,
                    source_key=pdf_url,
                    title=title,
                    source_url=self._listing_url,
                    kind="pdf",
                    pdf_url=pdf_url,
                    is_likely_non_grocery=is_likely_non_grocery(filename),
                )
            )
        return discovered
