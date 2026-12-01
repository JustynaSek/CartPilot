"""Zero-cost unit & DB-backed tests for Phase 2 Flyer Vision ingestion pipeline.

Generates real multi-page PDFs strictly in RAM (PIL) and mocks all Vision LLM calls via
PydanticAI `FunctionModel` ($0 API calls).
"""

import io
from collections.abc import AsyncIterator
from datetime import date
from decimal import Decimal

import pytest
from PIL import Image
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart, UserPromptPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from src.core.config import Settings, get_settings
from src.core.models_registry import get_flyer_model, resolve_model
from src.db.models import AgentRun, Offer
from src.db.repositories import OfferRepository
from src.domain.offer_utils import compute_offer_hash, normalize_store_name, resolve_offer
from src.domain.schemas import OfferExtraction
from src.interfaces.telegram.formatters import format_flyer_result
from src.providers.pdf_flyer_provider import render_pdf_pages_to_jpeg
from src.services.flyer_service import FlyerPersistResult, FlyerService


def _make_in_memory_pdf(num_pages: int = 3) -> bytes:
    """Create a valid multi-page PDF in RAM using Pillow (no external files)."""
    pages = [Image.new("RGB", (300, 400), color=(240 - i * 10, 240, 245)) for i in range(num_pages)]
    buf = io.BytesIO()
    pages[0].save(buf, format="PDF", save_all=True, append_images=pages[1:])
    return buf.getvalue()


def _tool_reply(info: AgentInfo, payload: dict[str, object]) -> ModelResponse:
    return ModelResponse(parts=[ToolCallPart(tool_name=info.output_tools[0].name, args=payload)])


def _extract_prompt_text(messages: list[ModelMessage]) -> str:
    chunks: list[str] = []
    for msg in messages:
        for part in msg.parts:
            if isinstance(part, UserPromptPart):
                if isinstance(part.content, str):
                    chunks.append(part.content)
                else:
                    chunks.extend(item for item in part.content if isinstance(item, str))
    return "\n".join(chunks)


@pytest.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(get_settings().database_url)
    try:
        try:
            conn = await engine.connect()
        except (OSError, TimeoutError) as exc:
            pytest.skip(f"PostgreSQL not reachable: {exc.__class__.__name__}")

        trans = await conn.begin()
        session = AsyncSession(
            bind=conn,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            await session.close()
            await trans.rollback()
            await conn.close()
    finally:
        await engine.dispose()


def test_flyer_model_registry_falls_back_to_fast() -> None:
    s_default = Settings(
        _env_file=None,  # type: ignore[call-arg]
        model_fast="google:gemini-3.5-flash",
        model_flyer=None,
        model_fallback=None,
    )
    assert get_flyer_model(s_default) == "google:gemini-3.5-flash"
    assert resolve_model(tier="flyer", settings=s_default) == "google:gemini-3.5-flash"

    s_custom = Settings(
        _env_file=None,  # type: ignore[call-arg]
        model_fast="google:gemini-3.5-flash",
        model_flyer="google:gemini-3.5-flash-lite",
        model_fallback="google:gemini-3.5-flash-lite",
    )
    # Same primary and fallback -> returns plain string without redundant FallbackModel wrapper
    assert resolve_model(tier="flyer", settings=s_custom) == "google:gemini-3.5-flash-lite"


def test_store_normalization_and_offer_hash_determinism() -> None:
    assert normalize_store_name("Delikatesy Centrum") == "delikatesy_centrum"
    assert normalize_store_name("Żabka / Łódź!") == "zabka_lodz"

    h1 = compute_offer_hash(
        store_name="lidl",
        normalized_name="filet z łososia",
        promo_price=Decimal("19.90"),
        valid_from=date(2026, 12, 1),
        valid_to=date(2026, 12, 6),
        conditions="Lidl Plus",
    )
    h2 = compute_offer_hash(
        store_name="LIDL",
        normalized_name="  Filet z łososia ",
        promo_price=Decimal("19.9"),
        valid_from=date(2026, 12, 1),
        valid_to=date(2026, 12, 6),
        conditions="lidl plus",
    )
    assert h1 == h2
    assert len(h1) == 64

    resolved = resolve_offer(
        OfferExtraction(
            product_name="Łosoś filet 300g",
            normalized_name="filet z łososia",
            category="ryby",
            promo_price=Decimal("19.90"),
        ),
        store_name="Lidl",
        default_valid_from=date(2026, 12, 1),
        default_valid_to=date(2026, 12, 6),
    )
    assert resolved.valid_from == date(2026, 12, 1)
    assert resolved.valid_to == date(2026, 12, 6)


def test_render_pdf_pages_to_jpeg_in_memory() -> None:
    pdf_bytes = _make_in_memory_pdf(num_pages=3)
    rendered = render_pdf_pages_to_jpeg(pdf_bytes, dpi=72, page_numbers=[1, 3])
    assert [p for p, _ in rendered] == [1, 3]
    for _, jpeg_bytes in rendered:
        assert jpeg_bytes.startswith(b"\xff\xd8\xff")  # valid JPEG magic header


def test_format_flyer_result() -> None:
    text = format_flyer_result(
        FlyerPersistResult(
            store_name="lidl",
            pages_processed=10,
            pages_skipped_non_grocery=3,
            offers_saved=42,
            valid_from=date(2026, 12, 1),
            valid_to=date(2026, 12, 6),
        )
    )
    assert "lidl" in text
    assert "42" in text
    assert "2026-12-01" in text


async def test_flyer_service_ingests_deduplicates_and_upserts_idempotently(
    db_session: AsyncSession,
) -> None:
    pdf_bytes = _make_in_memory_pdf(num_pages=3)

    def fake_flyer_vision(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        prompt = _extract_prompt_text(messages)
        if "Strona nr 1." in prompt:
            return _tool_reply(
                info,
                {
                    "page_valid_from": "2026-12-01",
                    "page_valid_to": "2026-12-06",
                    "is_non_grocery_page": False,
                    "offers": [
                        {
                            "product_name": "Łosoś atlantycki filet 300 g",
                            "normalized_name": "filet z łososia",
                            "category": "ryby",
                            "promo_price": "19.99",
                            "regular_price": "24.99",
                            "unit_price_normalized": "66.63",
                            "unit": "kg",
                            "conditions": "z aplikacją Lidl Plus",
                        }
                    ],
                },
            )
        if "Strona nr 2." in prompt:
            # Verify cover dates were propagated to page 2
            assert "2026-12-01" in prompt
            return _tool_reply(
                info,
                {
                    "is_non_grocery_page": False,
                    "offers": [
                        {
                            "product_name": "Czekolada gorzka 70% 100 g",
                            "normalized_name": "czekolada gorzka",
                            "category": "slodycze_i_przekaski",
                            "promo_price": "4.49",
                            "conditions": "przy zakupie 2 szt.",
                        },
                        {
                            "product_name": "Wszystkie słodycze Kinder",
                            "normalized_name": "słodycze kinder",
                            "category": "slodycze_i_przekaski",
                            "promo_price": None,
                            "conditions": "2+1 za grosz",
                        },
                    ],
                },
            )
        # Page 3: Parkside drill -> non-grocery page skipped
        return _tool_reply(
            info,
            {
                "is_non_grocery_page": True,
                "offers": [],
                "notes": "Narzędzia Parkside — pominięto.",
            },
        )

    offline_settings = Settings(_env_file=None, embeddings_enabled=False)  # type: ignore[call-arg]
    service = FlyerService(
        db_session,
        settings=offline_settings,
        flyer_model=FunctionModel(fake_flyer_vision),
    )

    # Run 1 (use an isolated store name & trigger_type so real DB rows never interfere)
    res1 = await service.ingest_pdf(
        pdf_bytes=pdf_bytes,
        store_name="Test Lidl Isolated",
        trigger_type="test_flyer_isolated",
        reference_date=date(2026, 12, 1),
        dpi=72,
    )
    assert res1.store_name == "test_lidl_isolated"
    assert res1.pages_processed == 3
    assert res1.pages_skipped_non_grocery == 1
    assert res1.offers_saved == 3
    assert res1.valid_from == date(2026, 12, 1)
    assert res1.valid_to == date(2026, 12, 6)

    # Run 2 (re-uploading same flyer must UPSERT without creating duplicates)
    res2 = await service.ingest_pdf(
        pdf_bytes=pdf_bytes,
        store_name="Test Lidl Isolated",
        trigger_type="test_flyer_isolated",
        reference_date=date(2026, 12, 1),
        dpi=72,
    )
    assert res2.offers_saved == 3

    active = await OfferRepository(db_session).list_active(
        store_names=["test_lidl_isolated"], on_date=date(2026, 12, 3)
    )
    assert len(active) == 3
    assert {o.normalized_name for o in active} == {
        "filet z łososia",
        "czekolada gorzka",
        "słodycze kinder",
    }

    db_offers = list(
        await db_session.scalars(select(Offer).where(Offer.store_name == "test_lidl_isolated"))
    )
    assert len(db_offers) == 3

    runs = list(
        await db_session.scalars(
            select(AgentRun).where(
                AgentRun.agent_name == "flyer_vision",
                AgentRun.trigger_type == "test_flyer_isolated",
            )
        )
    )
    assert len(runs) == 6  # 3 pages x 2 runs
