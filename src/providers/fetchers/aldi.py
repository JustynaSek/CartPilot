"""Aldi automated flyer fetcher (direct page images from `ipaper.ipapercms.dk`)."""

from __future__ import annotations

import logging
import re
from datetime import date
from urllib.parse import urljoin

import httpx

from src.providers.fetchers.base import DiscoveredFlyer, is_likely_non_grocery

logger = logging.getLogger(__name__)

ALDI_FLYERS_URL = "https://www.aldi.pl/gazetki.html"

_SUBPAGE_RE = re.compile(
    r'href=["\']((?:https?://www\.aldi\.pl)?/gazetki/[^"\'#]+\.html)["\']',
    re.I,
)
_IPAPER_IMG_RE = re.compile(
    r"https://ipaper\.ipapercms\.dk/[^\s\"'<>\\]+Image\.ashx\?PageNumber=(\d+)",
    re.I,
)
_ALDI_CW_RE = re.compile(r"(20\d{2})[_-]?cw(\d{1,2})", re.I)
_ALDI_SHORT_K_RE = re.compile(r"(?:^|[^0-9])(\d{2})k(\d{2})g\d+", re.I)


def parse_aldi_week_dates(slug: str) -> tuple[date | None, date | None]:
    """Parse ISO week from Aldi flyer slugs (e.g. `2026_cw49`, `24k32g07`) -> `(Mon, Sun)`."""
    year: int | None = None
    week: int | None = None
    if m := _ALDI_CW_RE.search(slug):
        year, week = int(m.group(1)), int(m.group(2))
    elif m := _ALDI_SHORT_K_RE.search(slug):
        year, week = 2000 + int(m.group(1)), int(m.group(2))

    if year is None or week is None:
        return None, None
    try:
        monday = date.fromisocalendar(year, week, 1)
        sunday = date.fromisocalendar(year, week, 7)
        return monday, sunday
    except ValueError:
        return None, None


class AldiFetcher:
    """Discovers Aldi flyers and collects ordered iPaper page image URLs."""

    store_name = "aldi"

    def __init__(self, listing_url: str = ALDI_FLYERS_URL) -> None:
        self._listing_url = listing_url

    async def discover(self, client: httpx.AsyncClient) -> list[DiscoveredFlyer]:
        resp = await client.get(self._listing_url, follow_redirects=True)
        resp.raise_for_status()

        subpages = sorted(
            {urljoin(str(resp.url), m) for m in _SUBPAGE_RE.findall(resp.text)}
        )
        discovered: list[DiscoveredFlyer] = []

        for sub_url in subpages:
            slug = sub_url.rsplit("/", maxsplit=1)[-1].removesuffix(".html")
            title = slug.replace("_", " ").replace("-", " ")
            valid_from, valid_to = parse_aldi_week_dates(slug)
            non_grocery = is_likely_non_grocery(slug)

            # Skip fetching subpage HTML when the slug is clearly archival or non-grocery.
            if non_grocery or (valid_to is not None and valid_to < date.today()):
                discovered.append(
                    DiscoveredFlyer(
                        store_name=self.store_name,
                        source_key=sub_url,
                        title=title,
                        source_url=sub_url,
                        kind="images",
                        page_image_urls=[],
                        valid_from=valid_from,
                        valid_to=valid_to,
                        is_likely_non_grocery=non_grocery,
                    )
                )
                continue

            try:
                sub_resp = await client.get(sub_url, follow_redirects=True)
                sub_resp.raise_for_status()
            except Exception as exc:
                logger.warning("Aldi subpage fetch failed (%s): %s", sub_url, exc)
                continue

            pages_by_num: dict[int, str] = {}
            for m in _IPAPER_IMG_RE.finditer(sub_resp.text):
                page_num = int(m.group(1))
                pages_by_num[page_num] = m.group(0)

            if not pages_by_num:
                continue

            ordered_urls = [pages_by_num[n] for n in sorted(pages_by_num)]
            discovered.append(
                DiscoveredFlyer(
                    store_name=self.store_name,
                    source_key=sub_url,
                    title=title,
                    source_url=sub_url,
                    kind="images",
                    page_image_urls=ordered_urls,
                    valid_from=valid_from,
                    valid_to=valid_to,
                    is_likely_non_grocery=False,
                )
            )
        return discovered
