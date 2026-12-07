"""Unit & integration tests for multi-format store support (`store_format`)."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import date
from decimal import Decimal

import httpx
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.database import create_engine
from src.db.models import User
from src.db.repositories import (
    OfferRepository,
    PriceBenchmarkRepository,
    PriceObservation,
)
from src.domain.offer_utils import (
    MULTI_FORMAT_STORES,
    compute_offer_hash,
    format_store_label,
    resolve_offer,
)
from src.domain.schemas import MatchedDeal, OfferExtraction, ShoppingAdviceOutput
from src.interfaces.telegram.formatters import (
    format_shopping_advice,
    format_store_format_prompt,
    format_store_format_saved,
)
from src.interfaces.telegram.keyboards import StoreFormatCallback, store_format_keyboard
from src.providers.fetchers.stokrotka import StokrotkaFetcher, detect_stokrotka_format
from src.services.profile_service import ProfileService


# ---------------------------------------------------------------------------
# 1. Pure offline unit tests
# ---------------------------------------------------------------------------
def test_detect_stokrotka_format_distinguishes_supermarket_market_express_and_chain_wide() -> None:
    assert detect_stokrotka_format("express-1477") == "express"
    assert detect_stokrotka_format("market-1478") == "market"
    assert detect_stokrotka_format("supermarket-1479") == "supermarket"
    assert detect_stokrotka_format("hity-na-start-1483") == ""
    assert detect_stokrotka_format("kupon-2x25-zl-1487") == ""


def test_compute_offer_hash_separates_formats_and_preserves_chain_wide_compat() -> None:
    base_kwargs = {
        "store_name": "stokrotka",
        "normalized_name": "masło ekstra",
        "promo_price": Decimal("5.99"),
        "valid_from": date(2026, 12, 1),
        "valid_to": date(2026, 12, 7),
    }
    h_default = compute_offer_hash(**base_kwargs)
    h_empty = compute_offer_hash(**base_kwargs, store_format="")
    h_express = compute_offer_hash(**base_kwargs, store_format="express")
    h_market = compute_offer_hash(**base_kwargs, store_format="market")

    assert h_default == h_empty
    assert len({h_empty, h_express, h_market}) == 3


@pytest.mark.asyncio
async def test_stokrotka_fetcher_tags_each_flyer_with_store_format() -> None:
    listing = """
    <a href="/oferta/gazetki-promocyjne/express-1477.html">Express</a>
    <a href="/oferta/gazetki-promocyjne/supermarket-1479.html">Supermarket</a>
    <a href="/oferta/gazetki-promocyjne/hity-na-start-1483.html">Hity</a>
    """
    subpage = '<a href="/IGETFILE/TOK123">PDF</a>'
    routes = {
        "https://stokrotka.pl/oferta/gazetki-promocyjne/": httpx.Response(200, text=listing),
        "https://stokrotka.pl/oferta/gazetki-promocyjne/express-1477.html": httpx.Response(
            200, text=subpage
        ),
        "https://stokrotka.pl/oferta/gazetki-promocyjne/supermarket-1479.html": httpx.Response(
            200, text=subpage
        ),
        "https://stokrotka.pl/oferta/gazetki-promocyjne/hity-na-start-1483.html": httpx.Response(
            200, text=subpage
        ),
    }

    def _handler(req: httpx.Request) -> httpx.Response:
        return routes.get(str(req.url), httpx.Response(404))

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        flyers = await StokrotkaFetcher().discover(client)

    by_title = {f.title: f.store_format for f in flyers}
    assert by_title == {
        "express 1477": "express",
        "supermarket 1479": "supermarket",
        "hity na start 1483": "",
    }


def test_formatters_and_keyboard_render_store_formats_cleanly() -> None:
    assert format_store_label("stokrotka", "express") == "Stokrotka Express"
    assert format_store_label("auchan", "hipermarket") == "Auchan Hipermarket"
    assert format_store_label("lidl", "") == "Lidl"

    advice = ShoppingAdviceOutput(
        summary_text="Taniej w Stokrotce Express.",
        recommended_stores=["stokrotka"],
        matched_deals=[
            MatchedDeal(
                store_name="stokrotka",
                store_format="express",
                product_name="Masło 200 g",
                promo_price=Decimal("4.99"),
            ),
            MatchedDeal(
                store_name="stokrotka",
                store_format="market",
                product_name="Masło 200 g",
                promo_price=Decimal("5.49"),
            ),
        ],
    )
    rendered = format_shopping_advice(advice, today=date(2026, 12, 4))
    assert "STOKROTKA EXPRESS" in rendered
    assert "STOKROTKA MARKET" in rendered

    prompt = format_store_format_prompt("stokrotka")
    assert "Stokrotka" in prompt
    assert "profilu" in prompt

    saved = format_store_format_saved("stokrotka", "express")
    assert "Zapisałam w Twoim profilu" in saved
    assert "Express" in saved

    kb = store_format_keyboard("stokrotka", MULTI_FORMAT_STORES["stokrotka"])
    cb = StoreFormatCallback.unpack(kb.inline_keyboard[0][0].callback_data or "")
    assert cb.store == "stokrotka"
    assert cb.fmt == "express"
    cb_all = StoreFormatCallback.unpack(kb.inline_keyboard[1][0].callback_data or "")
    assert cb_all.fmt == "all"


# ---------------------------------------------------------------------------
# 2. PostgreSQL integration tests (rolled back cleanly)
# ---------------------------------------------------------------------------
@pytest_asyncio.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    engine = create_engine()
    try:
        conn = await engine.connect()
    except (OSError, TimeoutError):
        await engine.dispose()
        pytest.skip("PostgreSQL not reachable (start Docker Compose to run integration tests)")

    trans = await conn.begin()
    factory = async_sessionmaker(bind=conn, expire_on_commit=False, autoflush=False)
    try:
        async with factory() as session:
            yield session
    finally:
        await trans.rollback()
        await conn.close()
        await engine.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_offers_and_benchmarks_keep_formats_separate_in_postgres(
    db_session: AsyncSession,
) -> None:
    unique_prod = f"jogurt naturalny {uuid.uuid4().hex[:6]}"
    extraction = OfferExtraction(
        product_name=f"Jogurt naturalny 400 g ({unique_prod})",
        normalized_name=unique_prod,
        category="nabial",
        promo_price=Decimal("3.49"),
        unit="szt",
    )
    offer_express = resolve_offer(
        extraction,
        store_name="stokrotka",
        store_format="express",
        default_valid_from=date(2099, 5, 1),
        default_valid_to=date(2099, 5, 7),
    )
    offer_market = resolve_offer(
        extraction.model_copy(update={"promo_price": Decimal("2.99")}),
        store_name="stokrotka",
        store_format="market",
        default_valid_from=date(2099, 5, 1),
        default_valid_to=date(2099, 5, 7),
    )

    offer_repo = OfferRepository(db_session)
    assert await offer_repo.upsert_offers([offer_express, offer_market]) == 2
    active = await offer_repo.list_active(store_names=["stokrotka"], on_date=date(2099, 5, 3))
    matched = {o.store_format: o.promo_price for o in active if o.normalized_name == unique_prod}
    assert matched == {"express": Decimal("3.49"), "market": Decimal("2.99")}

    bench_repo = PriceBenchmarkRepository(db_session)
    await bench_repo.record_observations(
        [
            PriceObservation(
                normalized_name=unique_prod,
                store_name="stokrotka",
                store_format="express",
                source_type="flyer",
                unit="szt",
                price=Decimal("3.49"),
                observed_at=date(2099, 5, 1),
            ),
            PriceObservation(
                normalized_name=unique_prod,
                store_name="stokrotka",
                store_format="market",
                source_type="flyer",
                unit="szt",
                price=Decimal("2.99"),
                observed_at=date(2099, 5, 1),
            ),
        ]
    )
    hits = await bench_repo.search_benchmarks(query_text=unique_prod, query_embedding=None)
    assert {h.store_format: h.min_price for h in hits} == {
        "express": Decimal("3.49"),
        "market": Decimal("2.99"),
    }


@pytest.mark.integration
@pytest.mark.asyncio
async def test_profile_service_asks_once_and_replaces_store_format_preference(
    db_session: AsyncSession,
) -> None:
    user = User(
        telegram_id=int(uuid.uuid4().int % 1_000_000_000),
        display_name="Format Tester",
        is_active=True,
    )
    db_session.add(user)
    await db_session.flush()

    svc = ProfileService(db_session)

    # Unconfigured multi-format store should be flagged; single-format stores ignored
    assert await svc.find_unconfigured_multi_format_stores(
        user.id, ["lidl", "stokrotka", "biedronka"]
    ) == ["stokrotka"]

    # Saving preference records rule and suppresses future prompts
    updated = await svc.set_store_format_preference(user.id, "stokrotka", "express")
    assert "Format sklepu stokrotka: express" in updated.custom_rules
    assert await svc.find_unconfigured_multi_format_stores(user.id, ["stokrotka"]) == []

    # Changing preference replaces the old rule cleanly (no duplicate rules)
    updated2 = await svc.set_store_format_preference(user.id, "stokrotka", "market")
    stokrotka_rules = [r for r in updated2.custom_rules if "stokrotka" in r.lower()]
    assert stokrotka_rules == ["Format sklepu stokrotka: market"]
