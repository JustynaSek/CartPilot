# Ewaluacja gazetek Vision — `lidl` (`Gazetka-30-11-00.pdf`)

Testowane strony: `1, 25` (2 str.)

## 1. Podsumowanie kosztów i szybkości

| Model | Oferty | Czas łączny | Koszt testu (USD) | Szac. 40 stron (USD / PLN) |
|---|---:|---:|---:|---:|
| `google:gemini-3.5-flash-lite` | 7 | 11.5 s | $0.0079 | $0.157 (~0.63 PLN) |
| `google:gemini-3.5-flash` | 0 | 165.3 s | $0.0000 | $0.000 (~0.00 PLN) |

## 2. Checklista ręcznej oceny (otwórz PDF obok raportu)
- [ ] **Kompletność:** czy model nie pominął produktów w rogach strony?
- [ ] **Warunki promocji:** czy dobrze odczytał *Lidl Plus / Moja Biedronka / 2+1*?
- [ ] **Jednostki i ceny/kg:** czy odróżnił cenę za 100 g od ceny za 1 kg?
- [ ] **Filtr niespożywki:** czy pominął narzędzia/odzież/AGD?

## 3. Szczegółowe wyniki per model i strona

### Model: `google:gemini-3.5-flash-lite`

#### Strona 1 — 6 ofert | 8.8s | $0.0067 | daty: `2026-11-30`..`2026-12-06`

| Produkt | Znormalizowana | Kat. | Promo | Reg. | Cena/jedn. | Warunki | Daty |
|---|---|---|---:|---:|---:|---|---|
| MLEKOVITA Mleko UHT 3,2% Twój Kubek 1 l | mleko uht 3,2% | `nabial` | **1.99** | 3.99 | 1.99/szt | Aktywuj kupon i zeskanuj aplikację Lidl Plus, przy zakupie 6 szt. | 2026-11-30..2026-12-06 |
| Banany, luzem 1 kg | banany luzem | `owoce` | **3.49** | 6.99 | 3.49/kg | Aktywuj kupon i zeskanuj aplikację Lidl Plus | 2026-11-30..2026-12-02 |
| Borówki amerykańskie 400 g | borówki amerykańskie | `owoce` | **19.99** | 27.99 | 49.98/szt | Aktywuj kupon i zeskanuj aplikację Lidl Plus | 2026-11-30..2026-12-02 |
| MLEKOVITA Ser gouda Kuchmistrza w plastrach, XXL 1 kg | ser gouda w plastrach | `nabial` | **16.99** | 29.89 | 16.99/kg | — | 2026-11-30..2026-12-02 |
| RZEŹNIK Polski kurczak - uda lub podudzia, XXL 1 kg | uda lub podudzia z kurczaka | `mieso` | **6.49** | — | 6.49/kg | — | 2026-11-30..2026-12-02 |
| PILOS Masło 82% Mleczna Krowa 200 g | masło ekstra | `nabial` | **2.99** | 4.99 | 14.95/szt | Tylko w pon., 30.11, Aktywuj kupon i zeskanuj aplikację Lidl Plus, przy zakupie 3 szt. | 2026-11-30..2026-11-30 |

#### Strona 25 — 1 ofert | 2.8s | $0.0012 | daty: `2026-11-30`..`2026-12-06`

| Produkt | Znormalizowana | Kat. | Promo | Reg. | Cena/jedn. | Warunki | Daty |
|---|---|---|---:|---:|---:|---|---|
| Deser - kaszka wysokobiałkowa Pilos 200 g | pudding proteinowy | `nabial` | **3.39** | — | —/szt | — | strona |

### Model: `google:gemini-3.5-flash`

#### Strona 1 — 0 ofert | 50.9s | $0.0000 | daty: `None`..`None`

_Brak ofert spożywczych._

#### Strona 25 — 0 ofert | 114.5s | $0.0000 | daty: `None`..`None`

_Brak ofert spożywczych._
