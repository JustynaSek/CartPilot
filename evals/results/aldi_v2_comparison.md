# Ewaluacja gazetek Vision — `aldi_v2` (`2026_CW49_Mo_Promotion_26k49g01.pdf`)

Testowane strony: `1, 25` (2 str.)

## 1. Podsumowanie kosztów i szybkości

| Model | Oferty | Czas łączny | Koszt testu (USD) | Szac. 40 stron (USD / PLN) |
|---|---:|---:|---:|---:|
| `google:gemini-3.5-flash-lite` | 18 | 8.8 s | $0.0074 | $0.149 (~0.60 PLN) |

## 2. Checklista ręcznej oceny (otwórz PDF obok raportu)
- [ ] **Kompletność:** czy model nie pominął produktów w rogach strony?
- [ ] **Warunki promocji:** czy dobrze odczytał *Lidl Plus / Moja Biedronka / 2+1*?
- [ ] **Jednostki i ceny/kg:** czy odróżnił cenę za 100 g od ceny za 1 kg?
- [ ] **Filtr niespożywki:** czy pominął narzędzia/odzież/AGD?

## 3. Szczegółowe wyniki per model i strona

### Model: `google:gemini-3.5-flash-lite`

#### Strona 1 — 10 ofert | 5.4s | $0.0043 | daty: `2026-11-30`..`2026-12-06`

| Produkt | Znormalizowana | Kat. | Promo | Reg. | Cena/jedn. | Warunki | Daty |
|---|---|---|---:|---:|---:|---|---|
| Mięso mielone z łopatki wieprzowej 500 g | mięso mielone wieprzowe | `mieso` | **5.50** | 10.99 | 11.00/szt | 1+1 gratis; limit 6 szt. na klienta | 2026-11-30..2026-12-06 |
| EDUSCHO Kawa mielona Family 500 g | kawa mielona | `napoje` | **18.99** | 37.99 | 37.98/szt | 1+1 gratis; czw. 3.12 - niedz. 6.12; limit 2 szt. na klienta | 2026-12-03..2026-12-06 |
| WESOŁY KURNIK Jaja z wolnego wybiegu L opak. 10 szt. | jaja z wolnego wybiegu | `nabial` | **9.74** | 12.99 | 0.97/szt | -50% na co drugi produkt | 2026-11-30..2026-12-06 |
| TRADER JOE'S Śliwki suszone 300 g | śliwki suszone | `owoce` | **5.99** | 8.99 | 19.98/szt | 2+1 gratis | 2026-11-30..2026-12-06 |
| ŁACIATE Masło ekstra 200 g | masło ekstra | `nabial` | **3.99** | 5.99 | 19.95/szt | -33% przy zakupie 2 szt.; limit 4 szt. na klienta | 2026-11-30..2026-12-06 |
| Piernik brzozowski 300 g | piernik | `slodycze_i_przekaski` | **4.99** | 7.99 | 16.63/szt | -37% przy zakupie 2 szt. | 2026-11-30..2026-12-06 |
| CHOCEUR Czekolada 200 g różne rodzaje | czekolada | `slodycze_i_przekaski` | **8.99** | 11.99 | 44.95/szt | -50% na co drugi produkt; mieszaj dowolnie | 2026-11-30..2026-12-06 |
| Pomidory malinowe klasa I | pomidor malinowy | `warzywa` | **11.99** | 19.99 | 11.99/kg | -40% | 2026-11-30..2026-12-06 |
| Awokado Hass sztuka | awokado hass | `warzywa` | **3.99** | 6.99 | 3.99/szt | — | 2026-11-30..2026-12-06 |
| Winogrono ciemne klasa I | winogrono ciemne | `owoce` | **7.99** | 9.99 | 7.99/kg | -20% | 2026-11-30..2026-12-06 |

#### Strona 25 — 8 ofert | 3.3s | $0.0031 | daty: `2026-11-30`..`2026-12-06`

| Produkt | Znormalizowana | Kat. | Promo | Reg. | Cena/jedn. | Warunki | Daty |
|---|---|---|---:|---:|---:|---|---|
| BISCOTTO Pierniki norymberskie 200 g | pierniki norymberskie | `slodycze_i_przekaski` | **5.99** | 8.99 | 44.95/szt | 2+1 gratis (cena regul. 8,99/szt.) | strona |
| BISCOTTO Pierniki w czekoladzie nadziewane / Precle piernikowe 700 g | pierniki w czekoladzie | `slodycze_i_przekaski` | **17.99** | — | 25.70/szt | — | strona |
| CHOCEUR Kuleczki czekoladowe Mleczne Myszki 130 g | kuleczki czekoladowe | `slodycze_i_przekaski` | **9.99** | — | 76.85/szt | — | strona |
| CHOCEUR Mleczne myszki 210 g | figurki z czekolady | `slodycze_i_przekaski` | **10.99** | 14.99 | 71.38/szt | -53% na co drugi produkt przy zakupie 2 szt. (cena za co drugą szt. 6,99, regul. 14,99) | strona |
| MOSER ROTH Kuleczki czekoladowe z nadzieniem 150 g | kuleczki czekoladowe | `slodycze_i_przekaski` | **13.99** | — | 93.27/szt | — | strona |
| MOSER ROTH Mieszanka belgijskich czekoladek 250 g | czekoladki belgijskie | `slodycze_i_przekaski` | **19.99** | — | 79.96/szt | — | strona |
| ZOZOLE Żelki zimowy mix 400 g | żelki | `slodycze_i_przekaski` | **6.99** | — | 17.48/szt | — | strona |
| Wszystkie słodycze Wintertraum & Seasons Best | słodycze | `slodycze_i_przekaski` | — | — | —/szt | Drugi tańszy produkt 40% taniej, mieszaj dowolnie (dotyczy wszystkich słodyczy Wintertraum & Seasons Best) | strona |
