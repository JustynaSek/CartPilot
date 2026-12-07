"""Biedronka automated flyer fetcher using headless Playwright to read the public leaflet widget."""

from __future__ import annotations

import contextlib
import logging
import re
from datetime import date, timedelta
from typing import Any

import httpx

from src.providers.fetchers.base import DiscoveredFlyer, is_likely_non_grocery

logger = logging.getLogger(__name__)

BIEDRONKA_FLYERS_URL = "https://www.biedronka.pl/pl/gazetki"

_PRESS_URL_RE = re.compile(
    r"https://www\.biedronka\.pl/pl/press,id,([a-zA-Z0-9]+),title,([a-zA-Z0-9_-]+)",
    re.I,
)
_BIEDRONKA_START_RE = re.compile(r"od[-_](\d{1,2})[-_](\d{1,2})(?:$|[-_])", re.I)


def parse_biedronka_slug_dates(
    slug: str,
    *,
    today: date | None = None,
    validity_days: int = 9,
) -> tuple[date | None, date | None]:
    """Parse `od-DD-MM` from Biedronka slugs to filter out stale flyers before Playwright runs."""
    m = _BIEDRONKA_START_RE.search(slug)
    if not m:
        return None, None
    ref = today or date.today()
    day, month = int(m.group(1)), int(m.group(2))
    year = ref.year
    # Handle Dec/Jan year boundary cleanly
    if month == 12 and ref.month == 1:
        year -= 1
    elif month == 1 and ref.month == 12:
        year += 1
    try:
        start = date(year, month, day)
    except ValueError:
        return None, None
    return start, start + timedelta(days=validity_days)


def parse_biedronka_leaflet_json(data: Any) -> list[str]:
    """Extract ordered single-page image URLs from Biedronka's `leaflet-api` JSON response.

    Prefers `images_mobile` (single pages — sharper for Vision LLM than 2-page desktop spreads),
    falling back to `images_desktop` if `images_mobile` is absent.
    """
    if not isinstance(data, dict):
        return []

    mobile = data.get("images_mobile")
    if isinstance(mobile, list) and mobile:
        ordered = sorted(
            (item for item in mobile if isinstance(item, dict)),
            key=lambda item: int(item.get("page", 0)),
        )
        urls = [
            item["image"].strip()
            for item in ordered
            if isinstance(item.get("image"), str) and item["image"].strip().startswith("http")
        ]
        if urls:
            return urls

    desktop = data.get("images_desktop")
    if isinstance(desktop, list) and desktop:
        ordered = sorted(
            (item for item in desktop if isinstance(item, dict)),
            key=lambda item: int(item.get("page", 0)),
        )
        urls: list[str] = []
        for item in ordered:
            imgs = item.get("images")
            if isinstance(imgs, list):
                for url in imgs:
                    if isinstance(url, str) and url.strip().startswith("http"):
                        urls.append(url.strip())
        return urls

    return []


async def _capture_leaflet_pages_via_playwright(
    press_urls: list[tuple[str, str, str]],
    *,
    timeout_ms: int = 30_000,
) -> dict[str, list[str]]:
    """Open each public Biedronka press page in headless Chromium and capture its leaflet JSON."""
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise RuntimeError(
            "Playwright is not installed. Run: uv sync --group browser && "
            "uv run playwright install chromium"
        ) from exc

    results: dict[str, list[str]] = {}
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        try:
            context = await browser.new_context(locale="pl-PL")
            page = await context.new_page()

            for press_id, _slug, url in press_urls:
                captured_json: list[Any] = []

                async def _on_response(resp: Any, bucket: list[Any] = captured_json) -> None:
                    if "leaflet-api" in resp.url and resp.status == 200:
                        with contextlib.suppress(Exception):
                            bucket.append(await resp.json())

                page.on("response", _on_response)
                try:
                    await page.goto(url, wait_until="networkidle", timeout=timeout_ms)
                except Exception as exc:
                    logger.warning("Biedronka Playwright navigation failed (%s): %s", url, exc)
                finally:
                    page.remove_listener("response", _on_response)

                for payload in captured_json:
                    urls = parse_biedronka_leaflet_json(payload)
                    if urls:
                        results[press_id] = urls
                        break
        finally:
            await browser.close()

    return results


class BiedronkaFetcher:
    """Discovers current Biedronka flyers via `/pl/gazetki` + headless Playwright widget capture."""

    store_name = "biedronka"

    def __init__(
        self,
        listing_url: str = BIEDRONKA_FLYERS_URL,
        *,
        timeout_ms: int = 30_000,
    ) -> None:
        self._listing_url = listing_url
        self._timeout_ms = timeout_ms

    async def discover(self, client: httpx.AsyncClient) -> list[DiscoveredFlyer]:
        resp = await client.get(self._listing_url, follow_redirects=True)
        resp.raise_for_status()

        seen_ids: dict[str, tuple[str, str, str]] = {}
        for m in _PRESS_URL_RE.finditer(resp.text):
            press_id, slug = m.group(1), m.group(2)
            if press_id not in seen_ids:
                canonical_url = f"https://www.biedronka.pl/pl/press,id,{press_id},title,{slug}"
                seen_ids[press_id] = (press_id, slug, canonical_url)

        discovered: list[DiscoveredFlyer] = []
        to_browse: list[tuple[str, str, str, date | None, date | None]] = []
        ref_today = date.today()

        for press_id, slug, url in seen_ids.values():
            title = slug.replace("-", " ")
            valid_from, valid_to = parse_biedronka_slug_dates(slug, today=ref_today)
            non_grocery = is_likely_non_grocery(slug)
            is_expired = valid_to is not None and valid_to < ref_today
            if non_grocery or is_expired:
                # Skip launching Playwright for non-grocery or already-expired flyers.
                discovered.append(
                    DiscoveredFlyer(
                        store_name=self.store_name,
                        source_key=press_id,
                        title=title,
                        source_url=url,
                        kind="images",
                        page_image_urls=[],
                        valid_from=valid_from,
                        valid_to=valid_to,
                        is_likely_non_grocery=non_grocery,
                    )
                )
            else:
                to_browse.append((press_id, slug, url, valid_from, valid_to))

        if to_browse:
            pages_by_id = await _capture_leaflet_pages_via_playwright(
                [(pid, slug, url) for pid, slug, url, _vf, _vt in to_browse],
                timeout_ms=self._timeout_ms,
            )
            for press_id, slug, url, valid_from, valid_to in to_browse:
                page_urls = pages_by_id.get(press_id, [])
                if not page_urls:
                    logger.warning(
                        "Biedronka press_id=%s (%s) returned no leaflet pages — skipping",
                        press_id,
                        slug,
                    )
                    continue
                discovered.append(
                    DiscoveredFlyer(
                        store_name=self.store_name,
                        source_key=press_id,
                        title=slug.replace("-", " "),
                        source_url=url,
                        kind="images",
                        page_image_urls=page_urls,
                        valid_from=valid_from,
                        valid_to=valid_to,
                        is_likely_non_grocery=False,
                    )
                )

        return discovered
