"""FRAC automated flyer fetcher (single-image `OGÓLNA.jpg` flyer with ETag versioning)."""

from __future__ import annotations

import logging
from urllib.parse import quote, urljoin

import httpx

from src.providers.fetchers.base import DiscoveredFlyer

logger = logging.getLogger(__name__)

FRAC_PAGE_URL = "https://frac.pl/gazetka.php"
FRAC_DEFAULT_LOCATION = "OGÓLNA"


class FracFetcher:
    """Discovers the current FRAC promotional flyer image (`OGÓLNA.jpg`).

    Because FRAC overwrites the same filename each week, ``discover`` issues a
    lightweight ``HEAD`` request and folds the server's ``ETag`` / ``Last-Modified``
    validator into ``source_key`` so weekly updates are detected automatically
    without re-parsing unchanged flyers.
    """

    store_name = "frac"

    def __init__(
        self,
        page_url: str = FRAC_PAGE_URL,
        location: str = FRAC_DEFAULT_LOCATION,
    ) -> None:
        self._page_url = page_url
        self._location = location

    async def discover(self, client: httpx.AsyncClient) -> list[DiscoveredFlyer]:
        encoded_name = quote(f"{self._location}.jpg")
        image_url = urljoin(self._page_url, f"img/gazetka/{encoded_name}")

        head_resp = await client.head(image_url, follow_redirects=True)
        head_resp.raise_for_status()

        etag = (head_resp.headers.get("etag") or "").strip().strip('"')
        last_modified = (head_resp.headers.get("last-modified") or "").strip()
        content_length = (head_resp.headers.get("content-length") or "").strip()
        version_token = etag or last_modified or content_length or "latest"

        return [
            DiscoveredFlyer(
                store_name=self.store_name,
                source_key=f"{image_url}#v={version_token}",
                title=f"FRAC gazetka {self._location.lower()}",
                source_url=self._page_url,
                kind="images",
                page_image_urls=[image_url],
                is_likely_non_grocery=False,
            )
        ]
