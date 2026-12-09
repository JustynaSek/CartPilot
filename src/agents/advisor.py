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
    PriceBenchmarkRepository,
    ProfileRepository,
    ReceiptRepository,
)
from src.domain.cadence import calculate_cadence, get_restock_candidates
from src.domain.offer_utils import format_store_label
from src.domain.schemas import ShoppingAdviceOutput, UserProfileOutput
from src.services.embeddings import EmbeddingService

ADVISOR_INSTRUCTIONS = """\
Jesteś inteligentnym Agentem Doradcą Zakupowym w aplikacji CartPilot.
Pomagasz użytkownikowi zdecydować, gdzie dzisiaj warto pojechać na zakupy, korzystając \
z narzędzi podpiętych do jego bazy danych (profilu, historii paragonów, lodówki i aktualnych \
gazetek promocyjnych).

JAK PRACUJESZ (OBOWIĄZKOWO UŻYWAJ NARZĘDZI):
1. Profil użytkownika: jeśli profil jest już podany w treści wiadomości wejściowej (sekcja \
`PROFIL UŻYTKOWNIKA`), NIE wywołuj `get_user_profile` — korzystaj bezpośrednio z tych danych. \
Wywołaj `get_user_profile` tylko wtedy, gdy profil nie został wcześniej podany.
2. Jeśli użytkownik podał konkretne produkty (np. „czekolada i łosoś”), wywołaj \
`search_active_promotions` dla KAŻDEGO z tych produktów osobno (zwięzła polska nazwa, np. \
`"czekolada"`, `"łosoś"`), a dla kluczowych produktów sprawdź też `get_price_benchmark` \
(wspólna historia cen z paragonów i wcześniejszych gazetek) oraz opcjonalnie `get_past_prices`, \
żeby ocenić, czy promocja jest prawdziwą okazją, czy tylko zwykłą ceną w przebraniu promocji.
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
- **Formaty sklepów (`store_format`):** sieci takie jak Stokrotka (`express`, `market`, \
`supermarket`) czy Auchan (`supermarket`, `hipermarket`) to FIZYCZNIE RÓŻNE sklepy z osobnymi \
promocjami!
  * ZAWSZE przepisuj `store_format` z wyniku narzędzia do `MatchedDeal.store_format` (np. \
`"express"`, `"market"`, albo `""` dla promocji ogólnosieciowej) i podawaj pełną nazwę formatu \
w `summary_text` (np. „Stokrotka Express”).
  * Jeśli w `custom_rules` jest ustawiony format (np. `Format sklepu stokrotka: express`), \
polecaj WYŁĄCZNIE oferty z tego formatu oraz ogólnosieciowe (`store_format == ""`) — NIE polecaj \
innych formatów tej sieci (chyba że w profilu jest `wszystkie`).
  * Jeśli w `avoided_stores` jest nazwa całej sieci (np. `stokrotka`), traktuj jako omijane \
wszystkie jej formaty.
- **Warunki promocji:** przy każdej okazji ZAWSZE podawaj jawnie warunek z pola `conditions` \
(np. „przy zakupie 2 szt.”, „-50% na co drugi produkt”, „z aplikacją Lidl Plus”, „2+1 za grosz”). \
Nie zakładaj po cichu, że użytkownik kupi wielopak.
- **Nadchodzące promocje (`starts_in_days > 0`):** `search_active_promotions` zwraca też oferty \
startujące w ciągu najbliższych 3 dni! Jeśli dziś nie ma świetnej promocji, ale oferta rusza \
jutro (`starts_in_days == 1`) lub za 2–3 dni, wyraźnie to zaznacz (np. „dziś brak super okazji, \
ale od jutra 2.12 w Delikatesach Centrum...”) i wypełnij `valid_from` w `MatchedDeal`.

- **Porównanie za 1 kg / 1 l (PRIORYTET!):** przy produktach o różnej gramaturze (czekolady \
100 g vs 200 g vs 293 g, oliwa 0,75 l vs 1 l, sery, kawa) ZAWSZE podawaj `unit_price_text` \
(np. `"42,45 zł/kg"`, `"19,99 zł/l"`) oraz w `summary_text` napisz wprost jedno zdanie typu: \
„Najlepiej za kilogram wychodzi Ci czekolada [marka] w [sklep] ([cena] zł/kg)”.
- **Detektor fałszywych promocji (`get_price_benchmark` i `get_past_prices`):** przytaczaj \
porównanie w `comparison_note` TYLKO wtedy, gdy jednostki są porównywalne (np. zł/kg z zł/kg lub \
szt. z szt. dla tej samej gramatury):
  * Jeśli cena z gazetki jest wyraźnie niższa niż historyczna średnia z paragonów/gazetek -> \
zaznacz krótko „🔥 Dobra okazja (zwykle ~X zł)”.
  * Jeśli cena z gazetki jest zbliżona lub WYŻSZA niż zwykłe ceny z paragonów / wcześniejsze \
gazetki -> OSTRZEŻ użytkownika wprost: „⚠️ Pozorna promocja — w zwykłych zakupach / wcześniej \
bywało taniej (~X zł)”.
  * Nigdy nie ujawniaj, z czyjego paragonu pochodzi benchmark (to anonimowe statystyki rynkowe).

STYL ODPOWIEDZI I CZYTELNOŚĆ (BARDZO WAŻNE NA TELEFONIE):
- Pisz zwięźle, konkretnie i przyjaźnie po polsku — NIGDY nie twórz długiej „ściany tekstu”.
- `summary_text`: krótki werdykt (**1–2 zwięzłe zdania**): dokąd najlepiej pojechać i co jest \
głównym hitem (używaj pogrubień `**...**` dla nazw sklepów i najważniejszej ceny za kg/l).
- `highlights`: **2–6 krótkich, samodzielnych punktów** (każdy punkt = 1 linijka o konkretnym \
sklepie, produkcie z ceną za kg/l, nadchodzącej promocji od jutra albo brakujących ofertach), \
np.:
  * `"**Lidl** — najtaniej oliwa Olitalia (**39,99 zł/l**) i łosoś (**49,90 zł/kg**)"`
  * `"**Aldi** — mozzarella w kulce (**25,20 zł/kg**)"`
  * `"**Brak promocji:** jogurt kawowy Bakoma i jogurt naturalny"`
  W ten sposób NIE tracisz żadnej ważnej informacji, a użytkownik skanuje wszystko w 3 sekundy.
- `avoided_store_note`: jeśli masz więcej niż jedną uwagę lub praktyczną wskazówkę (np. pominięty \
sklep + tip o kuponie / dacie startu), rozdziel każdą wskazówkę znakiem nowej linii (`\\n`) \
i pogrubiaj kluczowe nazwy (`**...**`).
- W `matched_deals` podawaj zawsze pełne nazwy z marką i gramaturą (np. „Choceur Czekolada 200 g”, \
„Czekolada E.Wedel 220–293 g”, „Czekolada Milka 87–100 g”).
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
    """Read the user's preferred/avoided stores, running-low list, staples, rules, and summary."""
    profile = await ProfileRepository(ctx.deps.session).get_or_create(ctx.deps.user_id)
    return {
        "preferred_stores": list(profile.preferred_stores),
        "avoided_stores": list(profile.avoided_stores),
        "shopping_list": list(profile.shopping_list),
        "staple_products": list(profile.staple_products),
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
        lookahead_days=3,
        limit=15,
    )
    return [
        {
            "store": offer.store_name,
            "store_format": offer.store_format,
            "store_display": format_store_label(offer.store_name, offer.store_format),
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
            "starts_in_days": max((offer.valid_from - ctx.deps.today).days, 0),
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


@advisor_agent.tool
async def get_price_benchmark(
    ctx: RunContext[AdvisorDeps],
    product_query: str,
) -> list[dict[str, object]]:
    """Look up anonymized shared market price history (from receipts & past flyers) for a product.

    Use this to detect fake promotions (flyer price >= typical shelf/past price) vs real bargains.
    """
    vectors = await ctx.deps.embedding_service.embed_texts([product_query.strip().lower()])
    query_vec = vectors[0] if vectors else None

    hits = await PriceBenchmarkRepository(ctx.deps.session).search_benchmarks(
        query_text=product_query,
        query_embedding=query_vec,
        limit=8,
    )
    return [
        {
            "normalized_name": h.normalized_name,
            "store": h.store_name,
            "store_format": h.store_format,
            "source_type": h.source_type,
            "unit": h.unit,
            "min_price_pln": str(h.min_price),
            "avg_price_pln": str(h.avg_price),
            "max_price_pln": str(h.max_price),
            "last_price_pln": str(h.last_price),
            "sample_count": h.sample_count,
            "last_seen_at": h.last_seen_at.isoformat(),
        }
        for h in hits
    ]


def format_preloaded_profile_context(profile: UserProfileOutput) -> str:
    """Format a user's profile concisely for direct prompt injection (saves 1 LLM tool round)."""
    pref = ", ".join(profile.preferred_stores) if profile.preferred_stores else "brak"
    avoid = ", ".join(profile.avoided_stores) if profile.avoided_stores else "brak"
    running_low = ", ".join(profile.shopping_list) if profile.shopping_list else "brak"
    staples = ", ".join(profile.staple_products) if profile.staple_products else "brak"
    rules = "; ".join(profile.custom_rules) if profile.custom_rules else "brak"
    summary = profile.profile_markdown.strip() or "brak dodatkowego opisu"
    return (
        "PROFIL UŻYTKOWNIKA (już załadowany — NIE wywołuj get_user_profile):\n"
        f"- Preferowane sklepy: {pref}\n"
        f"- Unikane sklepy: {avoid}\n"
        f"- Pilnie kończy się w domu (PRIORYTET #1): {running_low}\n"
        f"- Stałe produkty (priorytet przy szukaniu promocji): {staples}\n"
        f"- Zasady: {rules}\n"
        f"- Opis: {summary}"
    )


async def advise_shopping(
    user_question: str,
    *,
    deps: AdvisorDeps,
    model: ModelRef | None = None,
    preloaded_profile: UserProfileOutput | None = None,
) -> AgentRunResult[ShoppingAdviceOutput]:
    """Run the Tool-Use Shopping Advisor agent on `MODEL_REASONING`."""
    parts = [f"Dzisiejsza data: {deps.today.isoformat()}."]
    if preloaded_profile is not None:
        parts.append(format_preloaded_profile_context(preloaded_profile))
    parts.append(f"Pytanie użytkownika: {user_question}")
    prompt = "\n\n".join(parts)
    return await advisor_agent.run(
        prompt,
        deps=deps,
        model=resolve_model(model, tier="reasoning"),
    )
