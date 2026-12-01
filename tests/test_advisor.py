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
from src.interfaces.telegram.formatters import format_shopping_advice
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
        summary_text="Najlepiej pojechać dzisiaj do Aldi po czekoladę.",
        recommended_stores=["aldi", "lidl"],
        matched_deals=[
            MatchedDeal(
                store_name="aldi",
                product_name="Choceur Czekolada 200 g",
                promo_price=Decimal("8.99"),
                conditions="-50% na co drugi produkt",
                valid_to=date(2026, 12, 6),
                comparison_note="Taniej niż ostatnio (11.99 PLN).",
            )
        ],
        avoided_store_note="W Biedronce też jest promocja, ale wiem, że jej unikasz.",
    )
    html = format_shopping_advice(advice)
    assert "Rekomendacja zakupowa" in html
    assert "Choceur Czekolada 200 g" in html
    assert "8.99 PLN" in html
    assert "-50% na co drugi produkt" in html
    assert "unikasz" in html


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
