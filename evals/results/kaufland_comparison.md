# Ewaluacja gazetek Vision — `kaufland` (`Mocny-Start-30-11-2026-02-12-2026-00.pdf`)

Testowane strony: `1, 25` (2 str.)

## 1. Podsumowanie kosztów i szybkości

| Model | Oferty | Czas łączny | Koszt testu (USD) | Szac. 40 stron (USD / PLN) |
|---|---:|---:|---:|---:|
| `google:gemini-3.5-flash-lite` | 14 | 8.4 s | $0.0047 | $0.095 (~0.38 PLN) |
| `google:gemini-3.5-flash` | 6 | 40.2 s | $0.0115 | $0.231 (~0.92 PLN) |

## 2. Checklista ręcznej oceny (otwórz PDF obok raportu)
- [ ] **Kompletność:** czy model nie pominął produktów w rogach strony?
- [ ] **Warunki promocji:** czy dobrze odczytał *Lidl Plus / Moja Biedronka / 2+1*?
- [ ] **Jednostki i ceny/kg:** czy odróżnił cenę za 100 g od ceny za 1 kg?
- [ ] **Filtr niespożywki:** czy pominął narzędzia/odzież/AGD?

## 3. Szczegółowe wyniki per model i strona

### Model: `google:gemini-3.5-flash-lite`

#### Strona 1 — 6 ofert | 4.5s | $0.0021 | daty: `None`..`None`

| Produkt | Znormalizowana | Kat. | Promo | Reg. | Cena/jedn. | Warunki | Daty |
|---|---|---|---:|---:|---:|---|---|
| VELVET Papier toaletowy 3-warstwowy, biały, rumiankowy 12 szt. opakowanie | papier toaletowy | `chemia_i_dom` | **12.99** | 21.99 | 1.08/szt | — | strona |
| Stąd takie Dobre! Jaja z chowu ściółkowego klasa wagowa M 20 szt. opakowanie | jaja z chowu ściółkowego | `nabial` | **15.99** | — | 0.80/szt | — | strona |
| Polski kurczak tuszka 1 kg | kurczak tuszka | `mieso` | **7.99** | 10.99 | 7.99/kg | — | strona |
| Papryka czerwona luzem 1 kg | papryka czerwona | `warzywa` | **13.99** | 17.99 | 13.99/kg | — | strona |
| JACOBS KRÖNUNG Kawa rozpuszczalna różne rodzaje 220/200 g opakowanie | kawa rozpuszczalna | `napoje` | **26.99** | — | —/szt | — | strona |
| MLEKOVITA Ser żółty w plastrach różne rodzaje 150 g opakowanie | ser zolty w plastrach | `nabial` | **3.99** | — | 26.60/szt | — | strona |

#### Strona 25 — 8 ofert | 3.9s | $0.0026 | daty: `2026-11-26`..`2026-12-02`

| Produkt | Znormalizowana | Kat. | Promo | Reg. | Cena/jedn. | Warunki | Daty |
|---|---|---|---:|---:|---:|---|---|
| Tarczyński Krakowska sucha z szynki 550 g opakowanie | krakowska sucha z szynki | `mieso` | **19.99** | 29.99 | 36.35/szt | — | strona |
| Mark's Wędzonka bigosowa 100 g | wedzonka bigosowa | `mieso` | **1.99** | 2.79 | 19.90/g | — | strona |
| Krakus Filet gotowany z kurczaka lub indyka 160 g opakowanie | filet z indyka | `mieso` | **7.99** | 9.99 | 49.94/szt | — | strona |
| Krakus Szynka od Szwagra 90 g opakowanie | szynka od szwagra | `mieso` | **4.99** | 6.49 | 55.44/szt | — | strona |
| Sława Kiełbasa peerelowska 320 g opakowanie | kielbasa peerelowska | `mieso` | **13.99** | 17.89 | 37.47/szt | — | strona |
| Krakus Wędzonka krotoszyńska 100 g | wedzonka krotoszynska | `mieso` | **2.79** | 3.49 | 27.90/g | — | strona |
| Sokołów Pasztet z pieczoną gruszką 400 g opakowanie | pasztet | `mieso` | **18.99** | — | 47.48/szt | — | strona |
| Sokołów Szynka, Bekon pieczone, w plastrach 200 g opakowanie | szynka pieczona | `mieso` | **9.99** | 12.99 | 49.95/szt | — | strona |

### Model: `google:gemini-3.5-flash`

#### Strona 1 — 6 ofert | 38.5s | $0.0115 | daty: `2026-11-30`..`None`

| Produkt | Znormalizowana | Kat. | Promo | Reg. | Cena/jedn. | Warunki | Daty |
|---|---|---|---:|---:|---:|---|---|
| VELVET Papier toaletowy 3-warstwowy, biały, rumiankowy 12 szt. opakowanie | papier toaletowy | `chemia_i_dom` | **12.99** | 21.99 | 1.08/szt | — | strona |
| Stąd takie Dobre! Jaja z chowu ściółkowego klasa wagowa M 20 szt. opakowanie | jaja z chowu ściółkowego | `nabial` | **15.99** | — | 0.80/szt | — | strona |
| Polski kurczak tuszka 1 kg | tuszka z kurczaka | `mieso` | **7.99** | 10.99 | 7.99/kg | Cena do 6 kg | strona |
| Papryka czerwona luzem 1 kg | papryka czerwona | `warzywa` | **13.99** | 17.99 | 13.99/kg | — | strona |
| JACOBS KRÖNUNG Kawa rozpuszczalna różne rodzaje 220/200 g opakowanie | kawa rozpuszczalna | `napoje` | **26.99** | — | —/szt | — | strona |
| MLEKOVITA Ser żółty w plastrach różne rodzaje 150 g opakowanie | ser żółty w plastrach | `nabial` | **3.99** | — | 26.60/szt | — | strona |

#### Strona 25 — 0 ofert | 1.7s | $0.0000 | daty: `None`..`None`

_Brak ofert spożywczych._
