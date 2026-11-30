# Ewaluacja gazetek Vision — `aldi` (`2026_CW49_Mo_Promotion_26k49g01.pdf`)

Testowane strony: `1, 25` (2 str.)

## 1. Podsumowanie kosztów i szybkości

| Model | Oferty | Czas łączny | Koszt testu (USD) | Szac. 40 stron (USD / PLN) |
|---|---:|---:|---:|---:|
| `google:gemini-3.5-flash-lite` | 17 | 24.3 s | $0.0073 | $0.146 (~0.58 PLN) |
| `google:gemini-3.5-flash` | 17 | 59.7 s | $0.0367 | $0.735 (~2.94 PLN) |

## 2. Checklista ręcznej oceny (otwórz PDF obok raportu)
- [ ] **Kompletność:** czy model nie pominął produktów w rogach strony?
- [ ] **Warunki promocji:** czy dobrze odczytał *Lidl Plus / Moja Biedronka / 2+1*?
- [ ] **Jednostki i ceny/kg:** czy odróżnił cenę za 100 g od ceny za 1 kg?
- [ ] **Filtr niespożywki:** czy pominął narzędzia/odzież/AGD?

## 3. Szczegółowe wyniki per model i strona

### Model: `google:gemini-3.5-flash-lite`

#### Strona 1 — 10 ofert | 18.1s | $0.0042 | daty: `2026-11-30`..`2026-12-06`

| Produkt | Znormalizowana | Kat. | Promo | Reg. | Cena/jedn. | Warunki | Daty |
|---|---|---|---:|---:|---:|---|---|
| Wesoły Kurnik Jaja z wolnego wybiegu L opak. 10 szt. | jaja z wolnego wybiegu | `nabial` | **12.99** | 12.99 | 1.30/szt | -50% na drugi produkt | 2026-11-30..2026-12-06 |
| Mięsne Specjały Mięso mielone z łopatki wieprzowej 500 g | mięso mielone z łopatki wieprzowej | `mieso` | **10.99** | — | 21.98/szt | 1+1 gratis, Limit: 6 szt. na klienta | 2026-11-30..2026-12-06 |
| Trader Joe's Śliwki suszone opak. 300 g | śliwki suszone | `slodycze_i_przekaski` | **8.99** | — | 29.97/szt | 2+1 gratis | 2026-11-30..2026-12-06 |
| Eduscho Kawa mielona Family opak. 500 g | kawa mielona | `napoje` | **37.99** | — | 75.98/szt | 1+1 gratis, Limit: 2 szt. na klienta | 2026-12-03..2026-12-06 |
| Łaciate Masło ekstra opak. 200 g | masło ekstra | `nabial` | **5.99** | 5.99 | 19.95/szt | -33% przy zakupie 2 szt., Limit: 4 szt. na klienta | 2026-11-30..2026-12-06 |
| Piernik brzozowski opak. 300 g | piernik | `slodycze_i_przekaski` | **7.99** | 7.99 | 16.63/szt | -37% przy zakupie 2 szt. | 2026-11-30..2026-12-06 |
| Choceur Czekolada 200 g różne rodzaje | czekolada | `slodycze_i_przekaski` | **11.99** | 11.99 | 59.95/szt | Mieszaj dowolnie, -50% na drugi produkt | 2026-11-30..2026-12-06 |
| Pomidory malinowe klasa I | pomidory malinowe | `warzywa` | **11.99** | 19.99 | 11.99/kg | — | 2026-11-30..2026-12-06 |
| Awokado Hass sztuka | awokado hass | `warzywa` | **3.99** | 6.99 | —/szt | — | 2026-11-30..2026-12-06 |
| Winogrono ciemne klasa I | winogrono ciemne | `owoce` | **7.99** | 9.99 | 7.99/kg | — | 2026-11-30..2026-12-06 |

#### Strona 25 — 7 ofert | 6.2s | $0.0031 | daty: `2026-11-30`..`2026-12-06`

| Produkt | Znormalizowana | Kat. | Promo | Reg. | Cena/jedn. | Warunki | Daty |
|---|---|---|---:|---:|---:|---|---|
| BISCOTTO Pierniki norymberskie 200 g | pierniki norymberskie | `slodycze_i_przekaski` | **8.99** | — | 44.95/szt | 2+1 gratis | 2026-11-30..2026-12-06 |
| BISCOTTO Pierniki w czekoladzie nadziewane / Precle piernikowe 700 g | pierniki w czekoladzie | `slodycze_i_przekaski` | **17.99** | — | 25.70/szt | — | 2026-11-30..2026-12-06 |
| CHOCEUR Kuleczki czekoladowe Mleczne Myszki 130 g | kuleczki czekoladowe | `slodycze_i_przekaski` | **9.99** | — | 76.85/szt | — | 2026-11-30..2026-12-06 |
| CHOCEUR Mleczne myszki 210 g | figurki czekoladowe | `slodycze_i_przekaski` | **6.99** | 14.99 | 71.38/szt | -53% na co drugi produkt | 2026-11-30..2026-12-06 |
| MOSER ROTH Kuleczki czekoladowe z nadzieniem 150 g | kuleczki czekoladowe | `slodycze_i_przekaski` | **13.99** | — | 93.27/szt | — | 2026-11-30..2026-12-06 |
| MOSER ROTH Mieszanka belgijskich czekoladek 250 g | zestaw czekoladek | `slodycze_i_przekaski` | **19.99** | — | 79.96/szt | — | 2026-11-30..2026-12-06 |
| ZOZOLE Żelki zimowy mix 400 g | zelki | `slodycze_i_przekaski` | **6.99** | — | 17.48/szt | — | 2026-11-30..2026-12-06 |

### Model: `google:gemini-3.5-flash`

#### Strona 1 — 10 ofert | 28.0s | $0.0194 | daty: `2026-11-30`..`2026-12-06`

| Produkt | Znormalizowana | Kat. | Promo | Reg. | Cena/jedn. | Warunki | Daty |
|---|---|---|---:|---:|---:|---|---|
| MIĘSNE SPECJAŁY Mięso mielone z łopatki wieprzowej 500 g | mięso mielone z łopatki wieprzowej | `mieso` | **5.50** | 10.99 | 11.00/szt | 1+1 gratis, limit 6 szt. na klienta | 2026-11-30..2026-12-06 |
| WESOŁY KURNIK Jaja z wolnego wybiegu L 10 szt. | jaja z wolnego wybiegu l | `nabial` | **6.49** | 12.99 | —/szt | -50% na drugi produkt | strona |
| TRADER JOE'S Śliwki suszone 300 g | śliwki suszone | `owoce` | **5.99** | 8.99 | 19.97/szt | 2+1 gratis | strona |
| ŁACIATE Masło ekstra 200 g | masło ekstra | `nabial` | **3.99** | 5.99 | 19.95/szt | -33% przy zakupie 2 szt., limit 4 szt. na klienta | strona |
| EDUSCHO Kawa mielona Family 500 g | kawa mielona | `napoje` | **19.00** | 37.99 | 38.00/szt | 1+1 gratis, limit 2 szt. na klienta | 2026-12-03..2026-12-06 |
| Piernik brzozowski 300 g | piernik | `slodycze_i_przekaski` | **4.99** | 7.99 | 16.63/szt | -37% przy zakupie 2 szt. | strona |
| CHOCEUR Czekolada 200 g | czekolada | `slodycze_i_przekaski` | **5.99** | 11.99 | 29.95/szt | -50% na drugi produkt, mieszaj dowolnie | strona |
| Pomidory malinowe klasa I | pomidor malinowy | `warzywa` | **11.99** | 19.99 | 11.99/kg | — | strona |
| Awokado Hass | awokado hass | `owoce` | **3.99** | 6.99 | —/szt | — | strona |
| Winogrono ciemne klasa I | winogrono ciemne | `owoce` | **7.99** | 9.99 | 7.99/kg | — | strona |

#### Strona 25 — 7 ofert | 31.6s | $0.0174 | daty: `2026-11-30`..`2026-12-06`

| Produkt | Znormalizowana | Kat. | Promo | Reg. | Cena/jedn. | Warunki | Daty |
|---|---|---|---:|---:|---:|---|---|
| BISCOTTO Pierniki norymberskie 200 g | pierniki norymberskie | `slodycze_i_przekaski` | **5.99** | 8.99 | 44.95/szt | 2+1 gratis (przy zakupie 3 szt.) | strona |
| BISCOTTO Pierniki w czekoladzie nadziewane/Precle piernikowe 700 g | pierniki w czekoladzie | `slodycze_i_przekaski` | **17.99** | — | 25.70/szt | — | strona |
| CHOCEUR Kuleczki czekoladowe Mleczne Myszki 130 g | kuleczki czekoladowe | `slodycze_i_przekaski` | **9.99** | — | 76.85/szt | — | strona |
| CHOCEUR Mleczne myszki 210 g | mleczne myszki | `slodycze_i_przekaski` | **6.99** | 14.99 | 71.38/szt | przy zakupie 2 szt., -53% na drugi produkt | strona |
| MOSER ROTH Kuleczki czekoladowe z nadzieniem 150 g | kuleczki czekoladowe z nadzieniem | `slodycze_i_przekaski` | **13.99** | — | 93.27/szt | — | strona |
| MOSER ROTH Mieszanka belgijskich czekoladek 250 g | belgijskie czekoladki | `slodycze_i_przekaski` | **19.99** | — | 79.96/szt | — | strona |
| ZOZOLE Żelki zimowy mix 400 g | żelki | `slodycze_i_przekaski` | **6.99** | — | 17.48/szt | — | strona |
