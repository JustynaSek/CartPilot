"""Unit tests for Żabka and FRAC automated HTTP flyer fetchers."""

from __future__ import annotations

import httpx
import pytest

from src.domain.offer_utils import format_store_label
from src.providers.fetchers import FETCHERS, get_fetchers
from src.providers.fetchers.frac import FracFetcher
from src.providers.fetchers.zabka import ZabkaFetcher


class TestZabkaFetcher:
    @pytest.mark.asyncio
    async def test_discovers_publitas_pdfs_and_deduplicates_embeds(self) -> None:
        listing_html = """
        <html><body>
          <iframe src="https://gazetka.zabka.pl/gazetka-promocyjna-49-50-2026/?publitas_embed=maximized"></iframe>
          <iframe src="https://gazetka.zabka.pl/gazetka-promocyjna-49-50-2026/?other=1"></iframe>
        </body></html>
        """
        publitas_html = """
        <html><body>
          <a href="https://view.publitas.com/78746/3580392/pdfs/abc-123.pdf?dl=1">PDF</a>
        </body></html>
        """

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "www.zabka.pl":
                return httpx.Response(200, text=listing_html)
            if request.url.host == "gazetka.zabka.pl":
                return httpx.Response(200, text=publitas_html)
            return httpx.Response(404)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            flyers = await ZabkaFetcher().discover(client)

        assert len(flyers) == 1
        assert flyers[0].store_name == "zabka"
        assert flyers[0].kind == "pdf"
        assert flyers[0].pdf_url == "https://view.publitas.com/78746/3580392/pdfs/abc-123.pdf?dl=1"
        assert flyers[0].source_key == "https://gazetka.zabka.pl/gazetka-promocyjna-49-50-2026/"
        assert flyers[0].is_likely_non_grocery is False


class TestFracFetcher:
    @pytest.mark.asyncio
    async def test_uses_etag_so_weekly_overwrite_produces_new_flyer_hash(self) -> None:
        current_etag = '"etag-week-1"'

        def handler(request: httpx.Request) -> httpx.Response:
            assert request.method == "HEAD"
            assert request.url.path.endswith("/img/gazetka/OGÓLNA.jpg")
            return httpx.Response(200, headers={"ETag": current_etag, "Content-Length": "2048000"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            week1 = await FracFetcher().discover(client)
            current_etag = '"etag-week-2"'
            week2 = await FracFetcher().discover(client)

        assert len(week1) == 1
        assert week1[0].store_name == "frac"
        assert week1[0].kind == "images"
        assert week1[0].page_image_urls == ["https://frac.pl/img/gazetka/OG%C3%93LNA.jpg"]
        assert week1[0].flyer_hash != week2[0].flyer_hash


class TestRegistryAndLabels:
    def test_new_chains_registered_and_formatted_cleanly(self) -> None:
        for slug in ("zabka", "frac"):
            assert slug in FETCHERS

        selected = get_fetchers(["zabka", "frac"])
        assert [f.store_name for f in selected] == ["zabka", "frac"]

        assert format_store_label("zabka") == "Żabka"
        assert format_store_label("frac") == "FRAC"
