"""Żabka automated flyer fetcher (Publitas iframe -> direct PDF URL)."""

from __future__ import annotations

import logging
import re
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

from src.providers.fetchers.base import DiscoveredFlyer, is_likely_non_grocery

logger = logging.getLogger(__name__)

ZABKA_FLYERS_URL = "https://www.zabka.pl/gazetka-promocyjna/"

_PUBLITAS_IFRAME_RE = re.compile(
    r'src=["\'](https?://gazetka\.zabka\.pl/[^"\'?#]+/?(?:\?[^"\']*)?)["\']',
    re.I,
)
_PUBLITAS_PDF_RE = re.compile(
    r'https?://view\.publitas\.com/[^\s"\'<>]+\.pdf(?:\?[^\s"\'<>]*)?',
    re.I,
)


def _strip_query_and_fragment(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/") + "/", "", ""))


class ZabkaFetcher:
    """Discovers Żabka flyers embedded via Publitas on `/gazetka-promocyjna/`."""

    store_name = "zabka"

    def __init__(self, listing_url: str = ZABKA_FLYERS_URL) -> None:
        self._listing_url = listing_url

    async def discover(self, client: httpx.AsyncClient) -> list[DiscoveredFlyer]:
        resp = await client.get(self._listing_url, follow_redirects=True)
        resp.raise_for_status()

        iframe_urls: list[str] = []
        seen: set[str] = set()
        for raw in _PUBLITAS_IFRAME_RE.findall(resp.text):
            clean = _strip_query_and_fragment(urljoin(str(resp.url), raw))
            if clean not in seen:
                seen.add(clean)
                iframe_urls.append(clean)

        discovered: list[DiscoveredFlyer] = []
        for embed_url in iframe_urls:
            try:
                embed_resp = await client.get(embed_url, follow_redirects=True)
                embed_resp.raise_for_status()
            except Exception as exc:
                logger.warning("Żabka Publitas embed fetch failed (%s): %s", embed_url, exc)
                continue

            pdf_match = _PUBLITAS_PDF_RE.search(embed_resp.text)
            if not pdf_match:
                logger.warning("No Publitas PDF URL found in %s", embed_url)
                continue

            pdf_url = pdf_match.group(0).replace("&amp;", "&")
            slug = embed_url.rstrip("/").rsplit("/", maxsplit=1)[-1]
            title = slug.replace("-", " ")

            discovered.append(
                DiscoveredFlyer(
                    store_name=self.store_name,
                    source_key=embed_url,
                    title=title,
                    source_url=embed_url,
                    kind="pdf",
                    pdf_url=pdf_url,
                    is_likely_non_grocery=is_likely_non_grocery(slug),
                )
            )
        return discovered
