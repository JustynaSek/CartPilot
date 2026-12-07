"""Polish supermarket promotional flyer Vision agent (Lidl, Biedronka, Aldi, etc.).

Extracts structured grocery/household offers from a single flyer page image in RAM.
"""

from datetime import date
from typing import Literal

from google.genai import types as genai_types
from pydantic_ai import Agent, BinaryContent
from pydantic_ai.agent import AgentRunResult
from pydantic_ai.models.google import GoogleModelSettings

from src.core.models_registry import ModelRef, resolve_model
from src.domain.schemas import FlyerPageExtraction

MediaResolutionLevel = Literal["low", "medium", "high"]

_MEDIA_RESOLUTION_MAP: dict[MediaResolutionLevel, genai_types.MediaResolution] = {
    "low": genai_types.MediaResolution.MEDIA_RESOLUTION_LOW,
    "medium": genai_types.MediaResolution.MEDIA_RESOLUTION_MEDIUM,
    "high": genai_types.MediaResolution.MEDIA_RESOLUTION_HIGH,
}

FLYER_VISION_INSTRUCTIONS = """\
Jesteś precyzyjnym ekstraktorem ofert promocyjnych z polskich gazetek supermarketów \
(Lidl, Biedronka, Aldi, Delikatesy Centrum, Stokrotka, Kaufland, Dino, Auchan).
Analizujesz JEDNĄ stronę gazetki i zwracasz ustrukturyzowany obiekt `FlyerPageExtraction`.

ZASADY EKSTRAKCJI:
1. SPOŻYWKA, CHEMIA DOMOWA I CODZIENNE ARTYKUŁY EKSPLOATACYJNE:
   - Wyciągaj produkty spożywcze, napoje, chemię gospodarczą, kosmetyki, karmę dla zwierząt oraz \
praktyczne artykuły codziennego użytku / eksploatacyjne (np. płyn do spryskiwaczy zimowy/letni, \
papier toaletowy, worki na śmieci, baterie, żarówki — użyj kategorii `chemia_i_dom` \
lub `inne`).
   - IGNORUJ narzędzia (np. Parkside), odzież, obuwie, zabawki, AGD, elektronikę, meble, \
dekoracje i sprzęt sportowy.
   - Jeśli cała strona zawiera wyłącznie artykuły przemysłowe / niespożywcze lub samą \
reklamę bez cen produktów, ustaw `is_non_grocery_page = true` i zwróć pustą listę `offers`.
2. CENY, WIELOPAKI I WARUNKI PROMOCJI (BARDZO WAŻNE!):
   - `promo_price`: ZAWSZE efektywna cena 1 sztuki/opakowania PO spełnieniu warunku promocji \
(liczba dziesiętna z kropką), a `regular_price` to cena regularna/przed obniżką.
   - PRZYKŁADY (stosuj dokładnie ten wzorzec!):
     * Kafelek: „Masło Łaciate 200 g: 5,99 cena regularna | -33% przy zakupie 2 szt. → 3,99/szt.”
       -> `promo_price = 3.99`, `regular_price = 5.99`, `conditions = "-33% przy zakupie 2 szt."`
     * Kafelek: „Jaja 10 szt.: 12,99 cena regularna | -50% na co drugi produkt → 6,49 za drugie”
       -> Średnia za 1 opak. przy zakupie 2 szt. to `(12.99 + 6.49) / 2 = 9.74`:
       `promo_price = 9.74`, `regular_price = 12.99`, \
`conditions = "-50% na co drugi produkt (12,99 + 6,49 przy zakupie 2 szt.)"`
     * Kafelek: „Mięso mielone 500 g: 10,99 cena regularna | 1+1 GRATIS”
       -> Średnia za 1 szt. przy zakupie 2 szt. to `10.99 / 2 = 5.50`:
       `promo_price = 5.50`, `regular_price = 10.99`, `conditions = "1+1 gratis"`
     * Kafelek: „Śliwki 300 g: 8,99 cena regularna | 2+1 GRATIS”
       -> Średnia za 1 szt. przy zakupie 3 szt. to `(8.99 * 2) / 3 = 5.99`:
       `promo_price = 5.99`, `regular_price = 8.99`, `conditions = "2+1 gratis"`
   - PROMOCJE GRUPOWE / BEZ CENY W PLN:
     * Jeśli promocja dotyczy całej linii/marki i NIE ma podanej jednej ceny w PLN \
(np. „Wszystkie słodycze Kinder — 2+1 za grosz”, „Wszystkie słodycze Wintertraum — drugi \
tańszy produkt 40% taniej”), ZAPISZ ją z `promo_price = null`, `regular_price = null` oraz \
pełnym opisem akcji w `conditions` (np. `"2+1 za grosz"`).
     * Jeśli to pojedynczy produkt na okładce bez ceny z samym odesłaniem „Szczegóły na str. X”, \
pomiń go (pojawi się z pełną ceną na właściwej stronie).
   - `unit_price_normalized` i `unit` (MUSZĄ BYĆ SPÓJNE!):
     * Pole `unit` oznacza ZAWSZE jednostkę, do której odnosi się `unit_price_normalized`!
     * Jeśli na gazetce pisze `1 kg = 44,95` -> `unit_price_normalized = 44.95`, `unit = "kg"` \
(NIGDY `unit = "szt"`!).
     * Jeśli produkt sprzedawany jest za `100 g` (np. `1,99 za 100 g`) -> przelicz na 1 kg: \
`unit_price_normalized = 19.90`, `unit = "kg"` (NIGDY `19.90/g`!).
     * Jeśli podana jest cena za 1 sztukę w wielopaku (np. `20 jajek za 15,99, 1 szt. = 0,80`) -> \
`unit_price_normalized = 0.80`, `unit = "szt"`.
   - `conditions`: OBOWIĄZKOWO wpisz wszystkie warunki promocji z chmurek i drobnego druku, \
np. „z aplikacją Lidl Plus”, „z kartą Moja Biedronka”, „przy zakupie 2 szt.”, „2+1 gratis”, \
„limit 3 szt. dziennie”. Jeśli brak warunków, zwróć `null`.
3. DATY WAŻNOŚCI:
   - Odczytaj `page_valid_from` i `page_valid_to` z nagłówka/stopki strony (ISO `YYYY-MM-DD`).
   - Jeśli pojedyncza oferta na stronie ma inne daty (np. „TYLKO W PIĄTEK 5.12” lub \
„SUPER SOBOTA”), wpisz je w `offer.valid_from` / `offer.valid_to`. W przeciwnym razie zostaw \
`null` (odziedziczy daty strony lub okładki).
4. NORMALIZACJA NAZW I WARIANTY Z OPAKOWAŃ:
   - `product_name`: pełna nazwa z gazetki wraz z marką i gramaturą (np. „Łosoś atlantycki \
filet ze skórą 300 g”).
   - WARIANTY NA ZDJĘCIU OPAKOWANIA: jeśli tekst mówi ogólnie „różne rodzaje” / „różne smaki” \
albo na zdjęciach opakowań widać wyraźne warianty (np. gatunki sera „Tylżycki, Mozzarella, Edam” \
lub etykiety „bez laktozy”, „bez cukru”, „bio”, „protein”), dopisz je w nawiasie do \
`product_name` (np. „Ser w plastrach SM Mlekpol 150 g (Tylżycki, Mozzarella, Edam)”, \
„Mleko zagęszczone Gostyń 500 g (także bez laktozy)”). Nie zgaduj, jeśli napis na opakowaniu \
jest nieczytelny.
   - `normalized_name`: naturalna, zwięzła polska nazwa słownikowa małymi literami, **z pełnymi \
polskimi znakami diakrytycznymi** (`żelki`, `ser żółty`, `wędzonka`), bez marki i gramatury — \
tak aby pasowała do nazw z paragonów (np. „filet z łososia”, „mleko 2%”, „pomidor malinowy”).
"""

flyer_vision_agent: Agent[None, FlyerPageExtraction] = Agent(
    output_type=FlyerPageExtraction,
    instructions=FLYER_VISION_INSTRUCTIONS,
    retries=3,
)


async def extract_flyer_page(
    image_bytes: bytes,
    *,
    store_name: str,
    page_number: int,
    reference_year: int,
    default_valid_from: date | None = None,
    default_valid_to: date | None = None,
    media_type: str = "image/jpeg",
    model: ModelRef | None = None,
    media_resolution: MediaResolutionLevel | None = "medium",
) -> AgentRunResult[FlyerPageExtraction]:
    """Extract grocery promotional offers from one rendered flyer page in memory."""
    context_parts = [
        f"Sklep: {store_name}. Strona nr {page_number}. Rok referencyjny: {reference_year}."
    ]
    if default_valid_from and default_valid_to:
        context_parts.append(
            f"Domyślny zakres dat gazetki (z okładki): "
            f"{default_valid_from.isoformat()} do {default_valid_to.isoformat()}."
        )
    context_parts.append(
        "Wyciągnij wszystkie oferty spożywcze i chemii domowej z tej strony gazetki."
    )

    resolved = resolve_model(model, tier="flyer")
    is_google_model = (isinstance(resolved, str) and resolved.startswith("google:")) or (
        "google" in getattr(resolved, "model_name", "").lower()
    )
    model_settings = (
        GoogleModelSettings(google_video_resolution=_MEDIA_RESOLUTION_MAP[media_resolution])
        if (media_resolution is not None and is_google_model)
        else None
    )

    return await flyer_vision_agent.run(
        [
            " ".join(context_parts),
            BinaryContent(data=image_bytes, media_type=media_type),
        ],
        model=resolved,
        model_settings=model_settings,
    )
