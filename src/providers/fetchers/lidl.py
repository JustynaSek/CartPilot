"""Lidl automated flyer fetcher via public Schwarz Group leaflets REST API."""

from __future__ import annotations

import logging
import re
from datetime import date

import httpx

from src.providers.fetchers.base import DiscoveredFlyer, is_likely_non_grocery

logger = logging.getLogger(__name__)

LIDL_FLYERS_URL = "https://www.lidl.pl/c/nasze-gazetki/s10008614"
SCHWARZ_FLYER_API = "https://endpoints.leaflets.schwarz/v4/flyer"

_SLUG_RE = re.compile(
    r"https?://www\.lidl\.pl/l/pl/gazetki/([a-zA-Z0-9_-]+)/ar/",
    re.I,
)


def _parse_iso_date(value: object) -> date | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


class LidlFetcher:
    """Discovers Lidl flyers from the listing page and fetches PDF URLs + dates from Schwarz API."""

    store_name = "lidl"

    def __init__(
        self,
        listing_url: str = LIDL_FLYERS_URL,
        api_url: str = SCHWARZ_FLYER_API,
    ) -> None:
        self._listing_url = listing_url
        self._api_url = api_url

    async def discover(self, client: httpx.AsyncClient) -> list[DiscoveredFlyer]:
        resp = await client.get(self._listing_url, follow_redirects=True)
        resp.raise_for_status()

        slugs = sorted(set(_SLUG_RE.findall(resp.text)))
        discovered: list[DiscoveredFlyer] = []

        for slug in slugs:
            try:
                api_resp = await client.get(
                    self._api_url,
                    params={"flyer_identifier": slug, "region_id": "0"},
                    follow_redirects=True,
                )
                api_resp.raise_for_status()
                payload = api_resp.json()
            except Exception as exc:
                logger.warning("Lidl Schwarz API failed for slug=%s: %s", slug, exc)
                continue

            flyer = payload.get("flyer") if isinstance(payload, dict) else None
            if not isinstance(flyer, dict):
                continue

            pdf_url = flyer.get("pdfUrl")
            if not isinstance(pdf_url, str) or not pdf_url.startswith("http"):
                continue

            name = flyer.get("name")
            title = f"{name} ({slug})" if isinstance(name, str) and name else slug
            valid_from = _parse_iso_date(flyer.get("startDate"))
            valid_to = _parse_iso_date(flyer.get("endDate"))

            discovered.append(
                DiscoveredFlyer(
                    store_name=self.store_name,
                    source_key=pdf_url,
                    title=title,
                    source_url=f"https://www.lidl.pl/l/pl/gazetki/{slug}/ar/0",
                    kind="pdf",
                    pdf_url=pdf_url,
                    valid_from=valid_from,
                    valid_to=valid_to,
                    is_likely_non_grocery=is_likely_non_grocery(f"{title} {slug}"),
                )
            )
        return discovered
