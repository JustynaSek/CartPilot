"""Zero-cost unit tests for automated HTTP flyer fetchers and `FlyerSyncService`."""

from __future__ import annotations

import io
import json
from datetime import date
from decimal import Decimal

import httpx
import pytest
from PIL import Image
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from src.providers.fetchers import (
    DiscoveredFlyer,
    download_flyer_payload,
    get_fetchers,
    is_likely_non_grocery,
)
from src.providers.fetchers.aldi import AldiFetcher, parse_aldi_week_dates
from src.providers.fetchers.biedronka import (
    BiedronkaFetcher,
    parse_biedronka_leaflet_json,
    parse_biedronka_slug_dates,
)
from src.providers.fetchers.delikatesy_centrum import DelikatesyCentrumFetcher
from src.providers.fetchers.dino import DinoFetcher
from src.providers.fetchers.kaufland import KauflandFetcher
from src.providers.fetchers.lidl import LidlFetcher
from src.providers.fetchers.stokrotka import StokrotkaFetcher
from src.providers.pdf_flyer_provider import ImagePagesFlyerVisionProvider
from src.services.flyer_sync_service import FlyerSyncService


def _make_png_bytes(color: tuple[int, int, int] = (240, 240, 240)) -> bytes:
    img = Image.new("RGB", (64, 64), color=color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _mock_client(routes: dict[str, httpx.Response]) -> httpx.AsyncClient:
    def _handler(request: httpx.Request) -> httpx.Response:
        url_str = str(request.url)
        if url_str in routes:
            return routes[url_str]
        # Fallback match without query params if exact match absent
        base = url_str.split("?", maxsplit=1)[0]
        if base in routes:
            return routes[base]
        return httpx.Response(404, text=f"Not mocked: {url_str}")

    return httpx.AsyncClient(transport=httpx.MockTransport(_handler))


# ---------------------------------------------------------------------------
# 1. Registry & helper tests
# ---------------------------------------------------------------------------
def test_registry_returns_all_seven_fetchers_and_rejects_unknown() -> None:
    all_fetchers = get_fetchers()
    assert {f.store_name for f in all_fetchers} == {
        "biedronka",
        "kaufland",
        "lidl",
        "dino",
        "delikatesy_centrum",
        "stokrotka",
        "aldi",
    }
    subset = get_fetchers(["Lidl", "delikatesy centrum"])
    assert [f.store_name for f in subset] == ["lidl", "delikatesy_centrum"]

    with pytest.raises(ValueError, match="Unknown store"):
        get_fetchers(["nieistniejacy_sklep"])


def test_is_likely_non_grocery_filters_thematic_catalogs() -> None:
    assert is_likely_non_grocery("Barek-Kauflandu-26-11-2026.pdf") is True
    assert is_likely_non_grocery("karta-win-katalog-od-26-11") is True
    assert is_likely_non_grocery("2026_cw44_mo_special_zabawki") is True
    assert is_likely_non_grocery("Gazetka-tygodnia-26-11-2026-02-12-2026-00.pdf") is False
    assert is_likely_non_grocery("hity-na-start-1483") is False


# ---------------------------------------------------------------------------
# 2. Individual store fetcher tests (100% mocked httpx)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_kaufland_fetcher_parses_pdfs_and_dates() -> None:
    html = """
    <a href="https://assets.leaflets.schwarz/leaflets/pdfs/aaa/Gazetka-tygodnia-26-11-2026-02-12-2026-00.pdf">A</a>
    <a href="https://assets.leaflets.schwarz/leaflets/pdfs/bbb/Barek-Kauflandu-26-11-2026-09-12-2026-00.pdf">B</a>
    """
    async with _mock_client(
        {"https://sklep.kaufland.pl/gazeta-reklamowa.html": httpx.Response(200, text=html)}
    ) as client:
        flyers = await KauflandFetcher().discover(client)

    assert len(flyers) == 2
    by_title = {f.title: f for f in flyers}
    grocery = by_title["Gazetka tygodnia 26 11 2026 02 12 2026 00"]
    assert grocery.store_name == "kaufland"
    assert grocery.kind == "pdf"
    assert grocery.valid_from == date(2026, 11, 26)
    assert grocery.valid_to == date(2026, 12, 2)
    assert grocery.is_likely_non_grocery is False

    wine = by_title["Barek Kauflandu 26 11 2026 09 12 2026 00"]
    assert wine.is_likely_non_grocery is True


@pytest.mark.asyncio
async def test_lidl_fetcher_queries_schwarz_rest_api() -> None:
    listing_html = """
    <a href="https://www.lidl.pl/l/pl/gazetki/gazetka-30-11-pon-kw49/ar/0?_ab=1">Lidl</a>
    """
    schwarz_json = {
        "flyer": {
            "name": "Gazetka",
            "startDate": "2026-11-30",
            "endDate": "2026-12-05",
            "pdfUrl": "https://assets.leaflets.schwarz/leaflets/pdfs/xyz/Gazetka-30-11.pdf",
        }
    }
    schwarz_url = (
        "https://endpoints.leaflets.schwarz/v4/flyer"
        "?flyer_identifier=gazetka-30-11-pon-kw49&region_id=0"
    )
    routes = {
        "https://www.lidl.pl/c/nasze-gazetki/s10008614": httpx.Response(200, text=listing_html),
        schwarz_url: httpx.Response(200, json=schwarz_json),
    }
    async with _mock_client(routes) as client:
        flyers = await LidlFetcher().discover(client)

    assert len(flyers) == 1
    assert flyers[0].store_name == "lidl"
    assert flyers[0].valid_from == date(2026, 11, 30)
    assert flyers[0].valid_to == date(2026, 12, 5)
    assert flyers[0].pdf_url == "https://assets.leaflets.schwarz/leaflets/pdfs/xyz/Gazetka-30-11.pdf"


@pytest.mark.asyncio
async def test_dino_fetcher_discovers_api_pdfs_and_ignores_forms() -> None:
    html = """
    <a href="https://api.marketdino.pl/media/filer_public/aa/dino_49_vr9.pdf">Gazetka</a>
    <a href="https://marketdino.pl/docs/FORMULARZ_REKLAMACYJNY.pdf">Form</a>
    """
    async with _mock_client(
        {"https://marketdino.pl/gazetki/lista/standard": httpx.Response(200, text=html)}
    ) as client:
        flyers = await DinoFetcher().discover(client)

    assert len(flyers) == 1
    assert flyers[0].store_name == "dino"
    assert flyers[0].pdf_url == "https://api.marketdino.pl/media/filer_public/aa/dino_49_vr9.pdf"


@pytest.mark.asyncio
async def test_delikatesy_centrum_fetcher_reads_next_data_metadata() -> None:
    next_data = {
        "props": {
            "pageProps": {
                "booklets": [
                    {
                        "title": "Oferta tygodniowa",
                        "validFrom": "2026-12-01",
                        "validTo": "2026-12-07",
                        "pdf": "https://static.delikatesy.pl/booklet_pdfs/abc123.pdf",
                    }
                ]
            }
        }
    }
    html = f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(next_data)}</script>'
    async with _mock_client(
        {"https://www.delikatesy.pl/gazetki": httpx.Response(200, text=html)}
    ) as client:
        flyers = await DelikatesyCentrumFetcher().discover(client)

    assert len(flyers) == 1
    assert flyers[0].title == "Oferta tygodniowa"
    assert flyers[0].valid_from == date(2026, 12, 1)
    assert flyers[0].valid_to == date(2026, 12, 7)


@pytest.mark.asyncio
async def test_stokrotka_fetcher_resolves_igetfile_pdf() -> None:
    listing = '<a href="/oferta/gazetki-promocyjne/hity-na-start-1483.html">Hity</a>'
    subpage = '<a href="/IGETFILE/ABC123token==">Pobierz PDF</a>'
    routes = {
        "https://stokrotka.pl/oferta/gazetki-promocyjne/": httpx.Response(200, text=listing),
        "https://stokrotka.pl/oferta/gazetki-promocyjne/hity-na-start-1483.html": httpx.Response(
            200, text=subpage
        ),
    }
    async with _mock_client(routes) as client:
        flyers = await StokrotkaFetcher().discover(client)

    assert len(flyers) == 1
    assert flyers[0].store_name == "stokrotka"
    assert flyers[0].pdf_url == "https://stokrotka.pl/IGETFILE/ABC123token=="
    assert flyers[0].source_key == "https://stokrotka.pl/oferta/gazetki-promocyjne/hity-na-start-1483.html"


@pytest.mark.asyncio
async def test_aldi_fetcher_orders_ipaper_pages_numerically() -> None:
    listing = '<a href="https://www.aldi.pl/gazetki/2099_cw49_oferta.html">Oferta</a>'
    subpage = """
    <img src="https://ipaper.ipapercms.dk/aldi-poland/2099/kw49/x/Image.ashx?PageNumber=10">
    <img src="https://ipaper.ipapercms.dk/aldi-poland/2099/kw49/x/Image.ashx?PageNumber=2">
    <img src="https://ipaper.ipapercms.dk/aldi-poland/2099/kw49/x/Image.ashx?PageNumber=1">
    """
    routes = {
        "https://www.aldi.pl/gazetki.html": httpx.Response(200, text=listing),
        "https://www.aldi.pl/gazetki/2099_cw49_oferta.html": httpx.Response(200, text=subpage),
    }
    async with _mock_client(routes) as client:
        flyers = await AldiFetcher().discover(client)

    assert len(flyers) == 1
    assert flyers[0].kind == "images"
    assert flyers[0].page_image_urls == [
        "https://ipaper.ipapercms.dk/aldi-poland/2099/kw49/x/Image.ashx?PageNumber=1",
        "https://ipaper.ipapercms.dk/aldi-poland/2099/kw49/x/Image.ashx?PageNumber=2",
        "https://ipaper.ipapercms.dk/aldi-poland/2099/kw49/x/Image.ashx?PageNumber=10",
    ]


# ---------------------------------------------------------------------------
# 3. Payload download + ImagePagesFlyerVisionProvider + Sync dry-run
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_download_flyer_payload_converts_page_images_to_jpeg() -> None:
    png_bytes = _make_png_bytes()
    flyer = DiscoveredFlyer(
        store_name="aldi",
        source_key="aldi-test",
        title="Aldi test",
        source_url="https://www.aldi.pl/gazetki/test.html",
        kind="images",
        page_image_urls=[
            "https://cdn.example/p1.png",
            "https://cdn.example/p2.png",
        ],
    )
    routes = {
        "https://cdn.example/p1.png": httpx.Response(200, content=png_bytes),
        "https://cdn.example/p2.png": httpx.Response(200, content=png_bytes),
    }
    async with _mock_client(routes) as client:
        payload = await download_flyer_payload(client, flyer, max_pages=1)

    assert len(payload.page_images) == 1
    page_num, jpeg_bytes = payload.page_images[0]
    assert page_num == 1
    assert jpeg_bytes[:2] == b"\xff\xd8"  # JPEG magic header


@pytest.mark.asyncio
async def test_image_pages_provider_extracts_offers_with_function_model() -> None:
    def _fake_llm(_messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        tool_name = info.output_tools[0].name
        return ModelResponse(
            parts=[
                ToolCallPart(
                    tool_name=tool_name,
                    args={
                        "page_valid_from": None,
                        "page_valid_to": None,
                        "is_non_grocery_page": False,
                        "offers": [
                            {
                                "product_name": "Masło Ekstra Mlekovita 200 g",
                                "normalized_name": "masło ekstra mlekovita",
                                "category": "nabial",
                                "promo_price": "4.99",
                                "regular_price": "7.49",
                                "unit": "szt",
                                "unit_price_normalized": "24.95",
                                "conditions": None,
                            }
                        ],
                    },
                )
            ]
        )

    provider = ImagePagesFlyerVisionProvider(
        pages=[(1, _make_png_bytes())],
        store_name="aldi",
        default_valid_from=date(2026, 12, 1),
        default_valid_to=date(2026, 12, 7),
        model=FunctionModel(_fake_llm),
    )
    summary = await provider.fetch_offers()

    assert summary.store_name == "aldi"
    assert summary.pages_processed == 1
    assert summary.valid_from == date(2026, 12, 1)
    assert summary.valid_to == date(2026, 12, 7)
    assert len(summary.offers) == 1
    assert summary.offers[0].promo_price == Decimal("4.99")


@pytest.mark.asyncio
async def test_sync_service_dry_run_filters_expired_and_non_grocery() -> None:
    class _FakeFetcher:
        store_name = "kaufland"

        async def discover(self, client: httpx.AsyncClient) -> list[DiscoveredFlyer]:
            return [
                DiscoveredFlyer(
                    store_name="kaufland",
                    source_key="new-grocery",
                    title="Gazetka tygodnia",
                    source_url="https://example/new",
                    kind="pdf",
                    pdf_url="https://example/new.pdf",
                    valid_from=date(2026, 12, 1),
                    valid_to=date(2026, 12, 7),
                ),
                DiscoveredFlyer(
                    store_name="kaufland",
                    source_key="old-grocery",
                    title="Stara gazetka",
                    source_url="https://example/old",
                    kind="pdf",
                    pdf_url="https://example/old.pdf",
                    valid_from=date(2026, 11, 1),
                    valid_to=date(2026, 11, 7),
                ),
                DiscoveredFlyer(
                    store_name="kaufland",
                    source_key="wine-cat",
                    title="Barek Kauflandu",
                    source_url="https://example/wine",
                    kind="pdf",
                    pdf_url="https://example/wine.pdf",
                    valid_from=date(2026, 12, 1),
                    valid_to=date(2026, 12, 14),
                    is_likely_non_grocery=True,
                ),
            ]

    async with _mock_client({}) as client:
        service = FlyerSyncService(None, http_client=client)
        report = await service.sync_stores(
            fetchers=[_FakeFetcher()],
            dry_run=True,
            today=date(2026, 12, 2),
        )

    assert report.dry_run is True
    assert report.total_would_ingest == 1
    statuses = {item.title: item.status for item in report.items}
    assert statuses == {
        "Gazetka tygodnia": "would_ingest",
        "Stara gazetka": "skipped_expired",
        "Barek Kauflandu": "skipped_non_grocery",
    }


# ---------------------------------------------------------------------------
# 4. Biedronka leaflet JSON parser & fetcher (mocked Playwright, zero network)
# ---------------------------------------------------------------------------
def test_parse_biedronka_leaflet_json_prefers_ordered_mobile_pages() -> None:
    payload = {
        "images_desktop": [
            {"page": 0, "images": ["", "https://cdn/desktop-0.png"]},
        ],
        "images_mobile": [
            {"page": 2, "image": "https://cdn/mobile-2.png"},
            {"page": 0, "image": "https://cdn/mobile-0.png"},
            {"page": 1, "image": "https://cdn/mobile-1.png"},
        ],
    }
    assert parse_biedronka_leaflet_json(payload) == [
        "https://cdn/mobile-0.png",
        "https://cdn/mobile-1.png",
        "https://cdn/mobile-2.png",
    ]


def test_parse_biedronka_leaflet_json_falls_back_to_desktop() -> None:
    payload = {
        "images_desktop": [
            {"page": 1, "images": ["https://cdn/p2.png", "https://cdn/p3.png"]},
            {"page": 0, "images": ["", "https://cdn/p1.png"]},
        ],
    }
    assert parse_biedronka_leaflet_json(payload) == [
        "https://cdn/p1.png",
        "https://cdn/p2.png",
        "https://cdn/p3.png",
    ]


@pytest.mark.asyncio
async def test_biedronka_fetcher_skips_playwright_for_non_grocery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    html = """
    <a href="https://www.biedronka.pl/pl/press,id,abc123,title,oferta-tygodniowa#page=1">Food</a>
    <a href="https://www.biedronka.pl/pl/press,id,home99,title,home-od-21-11">Home</a>
    """
    browsed_ids: list[str] = []

    async def _fake_capture(
        press_urls: list[tuple[str, str, str]], *, timeout_ms: int = 30_000
    ) -> dict[str, list[str]]:
        browsed_ids.extend(pid for pid, _slug, _url in press_urls)
        return {"abc123": ["https://cdn/p1.png", "https://cdn/p2.png"]}

    monkeypatch.setattr(
        "src.providers.fetchers.biedronka._capture_leaflet_pages_via_playwright",
        _fake_capture,
    )
    async with _mock_client(
        {"https://www.biedronka.pl/pl/gazetki": httpx.Response(200, text=html)}
    ) as client:
        flyers = await BiedronkaFetcher().discover(client)

    assert browsed_ids == ["abc123"]
    by_key = {f.source_key: f for f in flyers}
    assert by_key["home99"].is_likely_non_grocery is True
    assert by_key["abc123"].is_likely_non_grocery is False
    assert by_key["abc123"].page_image_urls == ["https://cdn/p1.png", "https://cdn/p2.png"]


def test_archival_date_parsers_and_lidl_catalog_filter() -> None:
    # Aldi ISO week slugs (including 2024/2025 archival slugs)
    vf_24, vt_24 = parse_aldi_week_dates("24k32g07")
    assert vf_24 == date(2024, 8, 5)
    assert vt_24 == date(2024, 8, 11)

    vf_49, vt_49 = parse_aldi_week_dates("2026_cw49_mo_promotion_26k49g01")
    assert vf_49 == date(2026, 11, 30)
    assert vt_49 == date(2026, 12, 6)

    # Biedronka `od-DD-MM` slug dates (including Dec -> Jan boundary)
    b_from, b_to = parse_biedronka_slug_dates("hity-od-21-11", today=date(2026, 12, 4))
    assert b_from == date(2026, 11, 21)
    assert b_to == date(2026, 11, 30)  # already expired on 2026-12-04!

    # Household/cleaning and sweets catalogs must NOT be filtered out as non-grocery
    assert is_likely_non_grocery("Katalog DC48 Produkty pomocne w świątecznych porządkach") is False
    assert is_likely_non_grocery("wszystkie-kalendarze-adwentowe-1489") is False
    assert is_likely_non_grocery("Gazetka (gazetka-03-12-czw-kw49)") is False
