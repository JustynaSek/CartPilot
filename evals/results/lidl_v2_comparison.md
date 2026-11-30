# Ewaluacja gazetek Vision — `lidl_v2` (`Gazetka-30-11-00.pdf`)

Testowane strony: `1` (1 str.)

## 1. Podsumowanie kosztów i szybkości

| Model | Oferty | Czas łączny | Koszt testu (USD) | Szac. 40 stron (USD / PLN) |
|---|---:|---:|---:|---:|
| `google:gemini-3.5-flash-lite` | 8 | 4.6 s | $0.0037 | $0.148 (~0.59 PLN) |

## 2. Checklista ręcznej oceny (otwórz PDF obok raportu)
- [ ] **Kompletność:** czy model nie pominął produktów w rogach strony?
- [ ] **Warunki promocji:** czy dobrze odczytał *Lidl Plus / Moja Biedronka / 2+1*?
- [ ] **Jednostki i ceny/kg:** czy odróżnił cenę za 100 g od ceny za 1 kg?
- [ ] **Filtr niespożywki:** czy pominął narzędzia/odzież/AGD?

## 3. Szczegółowe wyniki per model i strona

### Model: `google:gemini-3.5-flash-lite`

#### Strona 1 — 8 ofert | 4.6s | $0.0037 | daty: `2026-11-30`..`2026-12-06`

| Produkt | Znormalizowana | Kat. | Promo | Reg. | Cena/jedn. | Warunki | Daty |
|---|---|---|---:|---:|---:|---|---|
| MLEKOVITA Mleko UHT 3,2% Twój Kubek 1 l | mleko uht 3.2% | `nabial` | **1.99** | 3.99 | 1.99/szt | Aktywuj kupon i zeskanuj aplikację -50% przy zakupie 6 szt. | 2026-11-30..2026-12-06 |
| Banany, luzem 1 kg | banany | `owoce` | **3.49** | 6.99 | 3.49/kg | Aktywuj kupon i zeskanuj aplikację -50% | 2026-11-30..2026-12-02 |
| Borówki amerykańskie 400 g | borówki amerykańskie | `owoce` | **19.99** | 27.99 | 49.98/szt | Aktywuj kupon i zeskanuj aplikację -28% | 2026-11-30..2026-12-02 |
| MLEKOVITA Ser gouda Kuchmistrza w plastrach, XXL 1 kg | ser gouda | `nabial` | **16.99** | 29.89 | 16.99/kg | -43% | 2026-11-30..2026-12-02 |
| RZEŹNIK Polski kurczak - uda lub podudzia, XXL 1 kg | kurczak uda podudzia | `mieso` | **6.49** | — | 6.49/kg | Taniej | 2026-11-30..2026-12-02 |
| PILOS Masło 82% Mleczna Krowa 200 g | masło | `nabial` | **2.99** | 4.99 | 14.95/szt | Aktywuj kupon i zeskanuj aplikację -40% przy zakupie 3 szt. Tylko w pon., 30.11 | 2026-11-30..2026-11-30 |
| E.WEDEL Ptasie Mleczko® 340 g | ptasie mleczko | `slodycze_i_przekaski` | — | — | —/szt | Aktywuj kupon i zeskanuj aplikację 1+1 gratis | 2026-11-30..2026-12-02 |
| Wszystkie słodycze Kinder | słodycze kinder | `slodycze_i_przekaski` | — | — | —/szt | 2+1 za grosz | 2026-11-30..2026-12-02 |
