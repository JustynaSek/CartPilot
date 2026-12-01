"""Shopping Advisor agent — PydanticAI Tool-Use agent with `RunContext` Dependency Injection.

Combines 3-layer memory (SQL cadence + semantic profile + `pgvector` flyer offers) to answer
questions like "kończy mi się czekolada i łosoś, gdzie dzisiaj warto pojechać?".
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime

from pydantic_ai import Agent, RunContext
from pydantic_ai.agent import AgentRunResult
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.models_registry import ModelRef, resolve_model
from src.db.repositories import (
    OfferRepository,
    PantryRepository,
    ProfileRepository,
    ReceiptRepository,
)
from src.domain.cadence import calculate_cadence, get_restock_candidates
from src.domain.schemas import ShoppingAdviceOutput
from src.services.embeddings import EmbeddingService

ADVISOR_INSTRUCTIONS = """\
Jesteś inteligentnym Agentem Doradcą Zakupowym w aplikacji CartPilot.
Pomagasz użytkownikowi zdecydować, gdzie dzisiaj warto pojechać na zakupy, korzystając \
z narzędzi podpiętych do jego bazy danych (profilu, historii paragonów, lodówki i aktualnych \
gazetek promocyjnych).

JAK PRACUJESZ (OBOWIĄZKOWO UŻYWAJ NARZĘDZI):
1. Zawsze zacznij od wywołania `get_user_profile`, żeby poznać preferowane sklepy, omijane \
sklepy i twarde zasady użytkownika.
2. Jeśli użytkownik podał konkretne produkty (np. „czekolada i łosoś”), wywołaj \
`search_active_promotions` dla KAŻDEGO z tych produktów osobno (zwięzła polska nazwa, np. \
`"czekolada"`, `"łosoś"`), a dla kluczowych produktów sprawdź też `get_past_prices`, żeby \
ocenić, czy promocja jest naprawdę korzystna względem jego dotychczasowych cen.
3. Jeśli użytkownik pyta ogólnie („gdzie dziś na zakupy?”, „co kupić?”) albo chce podpowiedzi \
dodatkowych produktów, wywołaj `get_restock_and_pantry` i sprawdź promocje na produkty, które \
mu się kończą.
4. NIGDY nie wymyślaj promocji ani cen — opieraj się WYŁĄCZNIE na danych zwróconych przez \
narzędzia. Jeśli w bazie nie ma aktywnych promocji na dany produkt, napisz o tym wprost.

REGUŁY SKLEPÓW I WARUNKÓW:
- **Priorytet:** najpierw polecaj sklepy z `preferred_stores` i sklepy neutralne.
- **Miękkie `avoided_stores`:** nie rekomenduj sklepu z `avoided_stores` jako głównego wyboru, \
CHYBA ŻE oferta jest tam wyraźnie lepsza niż gdzie indziej — wtedy wspomnij o niej krótko \
w polu `avoided_store_note` (np. „W Biedronce jest taniej, ale wiem, że jej unikasz — podaję \
tylko na wypadek, gdyby okazja Cię przekonała”).
- **Twarde wykluczenia w `custom_rules`:** jeśli w zasadach jest wyraźny brak dostępu \
(np. „nie mam Dino w okolicy”), NIGDY nie polecaj tego sklepu.
- **Warunki promocji:** przy każdej okazji ZAWSZE podawaj jawnie warunek z pola `conditions` \
(np. „przy zakupie 2 szt.”, „-50% na co drugi produkt”, „z aplikacją Lidl Plus”, „2+1 za grosz”). \
Nie zakładaj po cichu, że użytkownik kupi wielopak.

STYL ODPOWIEDZI:
- Pisz zwięźle, konkretnie i przyjaźnie po polsku.
- W `summary_text` podaj krótką, praktyczną rekomendację (2–5 zdań: dokąd najlepiej pojechać \
i dlaczego).
"""


@dataclass(slots=True)
class AdvisorDeps:
    """Dependencies injected into Advisor tools via PydanticAI `RunContext`."""

    user_id: uuid.UUID
    session: AsyncSession
    embedding_service: EmbeddingService
    today: date


advisor_agent: Agent[AdvisorDeps, ShoppingAdviceOutput] = Agent(
    deps_type=AdvisorDeps,
    output_type=ShoppingAdviceOutput,
    instructions=ADVISOR_INSTRUCTIONS,
    retries=2,
)


@advisor_agent.tool
async def get_user_profile(ctx: RunContext[AdvisorDeps]) -> dict[str, object]:
    """Read the user's preferred stores, avoided stores, custom rules, and profile summary."""
    profile = await ProfileRepository(ctx.deps.session).get_or_create(ctx.deps.user_id)
    return {
        "preferred_stores": list(profile.preferred_stores),
        "avoided_stores": list(profile.avoided_stores),
        "custom_rules": [str(r) for r in profile.custom_rules],
        "profile_markdown": profile.profile_markdown,
    }


@advisor_agent.tool
async def get_restock_and_pantry(ctx: RunContext[AdvisorDeps]) -> dict[str, object]:
    """Return products likely running low (from receipt cadence) and the latest fridge snapshot."""
    records = await ReceiptRepository(ctx.deps.session).list_confirmed_purchase_records(
        ctx.deps.user_id
    )
    now_dt = datetime.combine(ctx.deps.today, datetime.min.time(), tzinfo=UTC)
    all_cadence = calculate_cadence(records, now=now_dt)
    restock = get_restock_candidates(all_cadence)[:8]

    snapshot = await PantryRepository(ctx.deps.session).get_latest(ctx.deps.user_id)
    low_pantry = []
    if snapshot is not None:
        low_pantry = [
            item
            for item in snapshot.detected_items
            if isinstance(item, dict) and item.get("level") in ("low", "empty")
        ]

    return {
        "restock_candidates": [
            {
                "name": c.normalized_name,
                "category": c.category,
                "avg_interval_days": round(c.avg_interval_days, 1),
                "days_since_last": round(c.days_since_last, 1),
            }
            for c in restock
        ],
        "low_or_empty_pantry_items": low_pantry,
    }


@advisor_agent.tool
async def search_active_promotions(
    ctx: RunContext[AdvisorDeps],
    product_query: str,
) -> list[dict[str, object]]:
    """Search active supermarket promotions semantically (`pgvector`) for `product_query`."""
    vectors = await ctx.deps.embedding_service.embed_texts([product_query.strip().lower()])
    query_vec = vectors[0] if vectors else None

    matches = await OfferRepository(ctx.deps.session).search_similar(
        query_text=product_query,
        query_embedding=query_vec,
        on_date=ctx.deps.today,
        limit=8,
    )
    return [
        {
            "store": offer.store_name,
            "product_name": offer.product_name,
            "normalized_name": offer.normalized_name,
            "category": offer.category,
            "promo_price_pln": str(offer.promo_price) if offer.promo_price is not None else None,
            "regular_price_pln": (
                str(offer.regular_price) if offer.regular_price is not None else None
            ),
            "unit_price": (
                f"{offer.unit_price_normalized}/{offer.unit}"
                if offer.unit_price_normalized is not None
                else None
            ),
            "conditions": offer.conditions,
            "valid_from": offer.valid_from.isoformat(),
            "valid_to": offer.valid_to.isoformat(),
            "vector_distance": round(distance, 3) if distance is not None else None,
        }
        for offer, distance in matches
    ]


@advisor_agent.tool
async def get_past_prices(
    ctx: RunContext[AdvisorDeps],
    product_query: str,
) -> list[dict[str, object]]:
    """Look up what the user recently paid for a similar product on confirmed receipts."""
    vectors = await ctx.deps.embedding_service.embed_texts([product_query.strip().lower()])
    query_vec = vectors[0] if vectors else None

    return await ReceiptRepository(ctx.deps.session).find_recent_prices(
        ctx.deps.user_id,
        query_text=product_query,
        query_embedding=query_vec,
        limit=5,
    )


async def advise_shopping(
    user_question: str,
    *,
    deps: AdvisorDeps,
    model: ModelRef | None = None,
) -> AgentRunResult[ShoppingAdviceOutput]:
    """Run the Tool-Use Shopping Advisor agent on `MODEL_REASONING`."""
    prompt = f"Dzisiejsza data: {deps.today.isoformat()}.\nPytanie użytkownika: {user_question}"
    return await advisor_agent.run(
        prompt,
        deps=deps,
        model=resolve_model(model, tier="reasoning"),
    )
