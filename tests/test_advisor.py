"""Zero-cost unit & DB-backed tests for Chat Router, pgvector Offer search & Advisor Agent."""

from collections.abc import AsyncIterator
from datetime import date
from decimal import Decimal

import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from src.core.config import Settings, get_settings
from src.db.models import AgentRun
from src.db.repositories import OfferRepository, ProfileRepository, UserRepository
from src.domain.offer_utils import resolve_offer
from src.domain.schemas import (
    MatchedDeal,
    OfferExtraction,
    ShoppingAdviceOutput,
    UserProfileOutput,
)
from src.interfaces.telegram.formatters import (
    format_shopping_advice,
    format_shopping_advice_compact,
)
from src.interfaces.telegram.keyboards import AdviceDetailsCallback, advice_details_keyboard
from src.services.advisor_service import AdvisorService


def _unit_vec(index: int, dims: int = 768) -> list[float]:
    v = [0.0] * dims
    v[index] = 1.0
    return v


def _tool_reply(info: AgentInfo, payload: dict[str, object]) -> ModelResponse:
    return ModelResponse(parts=[ToolCallPart(tool_name=info.output_tools[0].name, args=payload)])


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


def test_format_shopping_advice() -> None:
    advice = ShoppingAdviceOutput(
        summary_text="Najlepiej za kilogram wychodzi Ci czekolada Choceur w Aldi (42,45 zł/kg).",
        recommended_stores=["aldi", "delikatesy_centrum"],
        matched_deals=[
            MatchedDeal(
                store_name="aldi",
                product_name="Choceur Czekolada 200 g",
                promo_price=Decimal("8.49"),
                unit_price_text="42,45 zł/kg",
                conditions="-50% na co drugi produkt",
                valid_from=date(2026, 11, 30),
                valid_to=date(2026, 12, 6),
            ),
            MatchedDeal(
                store_name="delikatesy_centrum",
                product_name="Oliwa Sansa 1 l",
                promo_price=Decimal("19.99"),
                unit_price_text="19,99 zł/l",
                valid_from=date(2026, 12, 3),
                valid_to=date(2026, 12, 9),
            ),
        ],
        avoided_store_note="W Biedronce też jest promocja, ale wiem, że jej unikasz.",
    )
    html = format_shopping_advice(advice, today=date(2026, 12, 1))
    assert "Plan zakupów" in html
    assert "ALDI" in html
    assert "DELIKATESY CENTRUM" in html
    assert "Choceur Czekolada 200 g" in html
    assert "8.49 zł" in html
    assert "42,45 zł/kg" in html
    assert "⏳ Oliwa Sansa 1 l" in html
    assert "[od 03.12]" in html
    assert "-50% na co drugi produkt" in html
    assert "unikasz" in html

    compact = format_shopping_advice_compact(advice)
    assert "Plan zakupów" in compact
    assert "Choceur" in compact
    assert "Oliwa Sansa" not in compact  # details stay hidden until user clicks expand

    kb = advice_details_keyboard("abc123", expanded=False)
    cb_data = kb.inline_keyboard[0][0].callback_data
    assert cb_data is not None
    unpacked = AdviceDetailsCallback.unpack(cb_data)
    assert unpacked.token == "abc123"
    assert unpacked.mode == "full"


async def test_offer_repo_pgvector_similarity_and_ilike_fallback(
    db_session: AsyncSession,
) -> None:
    repo = OfferRepository(db_session)
    # Use a far-future date window so real live offers in DB never collide with this test.
    today = date(2099, 6, 15)

    choco = resolve_offer(
        OfferExtraction(
            product_name="Choceur Czekolada 200 g",
            normalized_name="czekolada",
            category="slodycze_i_przekaski",
            promo_price=Decimal("8.99"),
            conditions="-50% na co drugi produkt",
        ),
        store_name="aldi",
        default_valid_from=date(2099, 6, 10),
        default_valid_to=date(2099, 6, 20),
    )
    salmon = resolve_offer(
        OfferExtraction(
            product_name="Łosoś filet 300 g",
            normalized_name="filet z łososia",
            category="ryby",
            promo_price=Decimal("19.99"),
        ),
        store_name="lidl",
        default_valid_from=date(2099, 6, 10),
        default_valid_to=date(2099, 6, 20),
    )
    expired = resolve_offer(
        OfferExtraction(
            product_name="Stara Czekolada",
            normalized_name="czekolada stara",
            category="slodycze_i_przekaski",
            promo_price=Decimal("1.99"),
        ),
        store_name="aldi",
        default_valid_from=date(2099, 5, 1),
        default_valid_to=date(2099, 5, 7),
    )

    await repo.upsert_offers(
        [choco, salmon, expired],
        embeddings=[_unit_vec(0), _unit_vec(1), _unit_vec(0)],
    )

    # Vector search near axis 0 -> finds active chocolate, skips salmon (dist=1.0) & expired
    vec_hits = await repo.search_similar(
        query_text="słodycze",
        query_embedding=_unit_vec(0),
        on_date=today,
        max_distance=0.5,
    )
    assert len(vec_hits) == 1
    assert vec_hits[0][0].normalized_name == "czekolada"
    assert vec_hits[0][1] == pytest.approx(0.0)

    # ILIKE fallback when query_embedding is None
    text_hits = await repo.search_similar(
        query_text="łosoś",
        query_embedding=None,
        on_date=today,
    )
    assert len(text_hits) == 1
    assert text_hits[0][0].store_name == "lidl"

    # Upcoming offer starting tomorrow (+1 day) is returned by default lookahead_days=3,
    # whereas an offer starting in 10 days is excluded.
    tomorrow_offer = resolve_offer(
        OfferExtraction(
            product_name="Czekolada od jutra",
            normalized_name="czekolada jutrzejsza",
            category="slodycze_i_przekaski",
            promo_price=Decimal("4.99"),
        ),
        store_name="delikatesy_centrum",
        default_valid_from=date(2099, 6, 16),
        default_valid_to=date(2099, 6, 22),
    )
    far_future_offer = resolve_offer(
        OfferExtraction(
            product_name="Czekolada za 10 dni",
            normalized_name="czekolada daleka",
            category="slodycze_i_przekaski",
            promo_price=Decimal("3.99"),
        ),
        store_name="delikatesy_centrum",
        default_valid_from=date(2099, 6, 25),
        default_valid_to=date(2099, 6, 30),
    )
    await repo.upsert_offers([tomorrow_offer, far_future_offer])

    upcoming_hits = await repo.search_similar(
        query_text="czekolada",
        query_embedding=None,
        on_date=today,
        lookahead_days=3,
    )
    names = {offer.normalized_name for offer, _ in upcoming_hits}
    assert "czekolada jutrzejsza" in names
    assert "czekolada daleka" not in names


async def test_advisor_service_router_and_tool_use_end_to_end(
    db_session: AsyncSession,
) -> None:
    user, _ = await UserRepository(db_session).get_or_create(
        telegram_id=888_100, display_name="Choco Fan", is_active=True
    )
    await ProfileRepository(db_session).save_profile(
        user.id,
        UserProfileOutput(
            profile_markdown="Lubi Aldi i Lidla, unika Biedronki.",
            preferred_stores=["aldi", "lidl"],
            avoided_stores=["biedronka"],
            custom_rules=["nie mam Dino w okolicy"],
        ),
    )

    today = date(2026, 12, 2)
    offer = resolve_offer(
        OfferExtraction(
            product_name="Choceur Czekolada 200 g",
            normalized_name="czekolada",
            category="slodycze_i_przekaski",
            promo_price=Decimal("8.99"),
            conditions="-50% na co drugi produkt",
        ),
        store_name="aldi",
        default_valid_from=date(2026, 11, 30),
        default_valid_to=date(2026, 12, 6),
    )
    await OfferRepository(db_session).upsert_offers([offer])

    router_fn = FunctionModel(
        lambda _m, info: _tool_reply(
            info,
            {"intent": "advice", "reason": "Użytkownik pyta gdzie kupić czekoladę."},
        )
    )

    # Multi-turn FunctionModel that invokes real @advisor_agent.tool functions!
    def advisor_with_tools(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        tool_returns = [
            part for msg in messages for part in msg.parts if isinstance(part, ToolReturnPart)
        ]
        if len(tool_returns) == 0:
            return ModelResponse(
                parts=[
                    ToolCallPart(tool_name="get_user_profile", args={}),
                    ToolCallPart(
                        tool_name="search_active_promotions",
                        args={"product_query": "czekolada"},
                    ),
                ]
            )
        # Verify real DB data was returned by our tools!
        returned_payloads = [part.content for part in tool_returns]
        assert any(
            isinstance(p, dict) and "aldi" in p.get("preferred_stores", [])
            for p in returned_payloads
        )
        assert any(
            isinstance(p, list)
            and any(d.get("product_name") == "Choceur Czekolada 200 g" for d in p)
            for p in returned_payloads
        )
        return _tool_reply(
            info,
            {
                "summary_text": "Jedź dzisiaj do Aldi — mają czekoladę Choceur po 8,99 zł.",
                "recommended_stores": ["aldi"],
                "matched_deals": [
                    {
                        "store_name": "aldi",
                        "product_name": "Choceur Czekolada 200 g",
                        "promo_price": "8.99",
                        "conditions": "-50% na co drugi produkt",
                        "valid_to": "2026-12-06",
                    }
                ],
            },
        )

    offline = Settings(_env_file=None, embeddings_enabled=False)  # type: ignore[call-arg]
    service = AdvisorService(
        db_session,
        settings=offline,
        router_model=router_fn,
        advisor_model=FunctionModel(advisor_with_tools),
    )

    routed = await service.classify_intent(user.id, "Gdzie dzisiaj kupić czekoladę?")
    assert routed.intent == "advice"

    advice = await service.get_advice(user.id, "Gdzie dzisiaj kupić czekoladę?", today=today)
    assert advice.recommended_stores == ["aldi"]
    assert advice.matched_deals[0].promo_price == Decimal("8.99")

    runs = list(await db_session.scalars(select(AgentRun).where(AgentRun.user_id == user.id)))
    assert sorted(r.agent_name for r in runs) == ["advisor", "chat_router"]
