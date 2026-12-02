"""Kaufland automated flyer fetcher (direct PDF links from `assets.leaflets.schwarz`)."""

from __future__ import annotations

import re
from datetime import date
from urllib.parse import unquote

import httpx

from src.providers.fetchers.base import DiscoveredFlyer, is_likely_non_grocery

KAUFLAND_FLYERS_URL = "https://sklep.kaufland.pl/gazeta-reklamowa.html"

_PDF_RE = re.compile(
    r"https://assets\.leaflets\.schwarz/leaflets/pdfs/[^\s\"'<>]+\.pdf",
    re.I,
)
_DATE_RANGE_RE = re.compile(
    r"(\d{2})-(\d{2})-(\d{4})-(\d{2})-(\d{2})-(\d{4})"
)


def _parse_dates_from_filename(filename: str) -> tuple[date | None, date | None]:
    m = _DATE_RANGE_RE.search(filename)
    if not m:
        return None, None
    try:
        d_from = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        d_to = date(int(m.group(6)), int(m.group(5)), int(m.group(4)))
        return d_from, d_to
    except ValueError:
        return None, None


class KauflandFetcher:
    """Discovers current Kaufland PDF flyers from the official promo page."""

    store_name = "kaufland"

    def __init__(self, listing_url: str = KAUFLAND_FLYERS_URL) -> None:
        self._listing_url = listing_url

    async def discover(self, client: httpx.AsyncClient) -> list[DiscoveredFlyer]:
        resp = await client.get(self._listing_url, follow_redirects=True)
        resp.raise_for_status()

        pdf_urls = sorted(set(_PDF_RE.findall(resp.text)))
        discovered: list[DiscoveredFlyer] = []
        for pdf_url in pdf_urls:
            filename = unquote(pdf_url.rsplit("/", maxsplit=1)[-1])
            title = filename.removesuffix(".pdf").replace("-", " ")
            valid_from, valid_to = _parse_dates_from_filename(filename)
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
                    is_likely_non_grocery=is_likely_non_grocery(filename),
                )
            )
        return discovered
