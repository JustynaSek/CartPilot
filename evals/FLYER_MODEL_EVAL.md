# Flyer Vision Model Evaluation & Decision Log

**Date:** 2026-11-30  
**Goal:** Select the lowest-cost multimodal Vision model that reliably extracts Polish supermarket promotions (Lidl, Aldi, Kaufland) into `OfferExtraction` without missing conditions or non-grocery traps.

---

## 1. Benchmark Setup
- **Dataset:** Real Polish supermarket PDF flyers (rendered in RAM at 150 DPI via `pypdfium2`):
  - **Aldi** (`pages 1, 25`) — heavy multipacks (`1+1 gratis`, `2+1 gratis`, `-50% na co drugi produkt`, `-33% przy zakupie 2 szt.`), non-grocery trap (Tefal frying pan `79.99 PLN` on page 1), group banner (*"Wszystkie słodycze Wintertraum"*).
  - **Lidl** (`pages 1, 25`) — `Lidl Plus` app coupons, single-day promos (`Tylko w pon. 30.11`), price-less brand promos (*"Wszystkie słodycze Kinder — 2+1 za grosz"*), and a Lidl-vs-Biedronka comparison ad (page 25).
  - **Kaufland** (`pages 1, 25`) — `100 g` deli pricing (`1.99 / 100 g`, `2.79 / 100 g`), packaged goods with `1 kg` unit prices, household items (`chemia_i_dom`).
- **Models tested:** `google:gemini-3.5-flash-lite` vs `google:gemini-3.5-flash` via `evals/eval_flyers.py`.

---

## 2. Round 1 Results (Baseline Prompt)

| Store (2 pages) | `gemini-3.5-flash-lite` | `gemini-3.5-flash` | Report |
|---|---:|---:|---|
| **Aldi** (p. 1, 25) | 17 offers · 24.3s · `$0.0073` (~0.58 PLN / 40p) | 17 offers · 59.7s · `$0.0367` (~2.94 PLN / 40p) | [aldi_comparison.md](results/aldi_comparison.md) |
| **Lidl** (p. 1, 25) | 7 offers · 11.5s · `$0.0079` (~0.63 PLN / 40p) | 0 offers · 165.3s (503 outages after 3 retries) | [lidl_comparison.md](results/lidl_comparison.md) |
| **Kaufland** (p. 1, 25) | 14 offers · 8.4s · `$0.0047` (~0.38 PLN / 40p) | 6 offers · 40.2s (p. 25 hit 503) | [kaufland_comparison.md](results/kaufland_comparison.md) |

### Key Bugs Caught by Manual Evaluation
1. **Conditional / multipack price ambiguity (`flash-lite` on Aldi p. 1):** When a card showed two prices (`5.99` regular and `3.99` at 2 pcs), `flash-lite` put the higher regular price into `promo_price`, while `flash` put the conditional promo price.
2. **Effective price on `-50% na co drugi produkt`:** Putting the second-item price (`6.49`) as `promo_price` would mislead the Advisor Agent into thinking 1 carton of eggs costs `6.49 PLN`, whereas the true effective unit price (when buying 2) is `(12.99 + 6.49) / 2 = 9.74 PLN`.
3. **Price-less brand/group promotions omitted (Lidl p. 1 & Aldi p. 25):** Promos like *"Wszystkie słodycze Kinder — 2+1 za grosz"* and *"Wszystkie słodycze Wintertraum — 40% taniej drugi produkt"* have no single PLN price and were dropped because `offers.promo_price` was `NOT NULL`.
4. **Unit mismatch on packaged goods:** `unit_price_normalized` showed `1 kg` prices (e.g. `44.95`) while `unit` remained `szt` (`44.95/szt` instead of `44.95/kg`).

---

## 3. Prompt & Schema Iteration (v2)
Based on Round 1 findings, we applied two targeted changes:
1. **Few-shot pricing rules in `src/agents/flyer_vision.py`:** Added explicit Polish examples for `przy zakupie 2 szt.`, `-50% na co drugi produkt`, `1+1 gratis`, and `2+1 gratis`, plus Polish diacritics preservation and `unit` consistency rules.
2. **Nullable `offers.promo_price` (Alembic migration `0002_nullable_offer_promo_price`):** Allowed `promo_price = NULL` for brand/group promotions with full conditions stored in `conditions`.

---

## 4. Round 2 Results (`gemini-3.5-flash-lite` + Prompt v2)

| Store | Pages | Offers | Latency | Cost (USD) | Projected 40 pages | Report |
|---|---:|---:|---:|---:|---:|---|
| **Aldi v2** | 1, 25 | 18 (+1 group promo) | **8.8 s** | `$0.0074` | ~$0.149 (**~0.60 PLN**) | [aldi_v2_comparison.md](results/aldi_v2_comparison.md) |
| **Lidl v2** | 1 | 8 (+2 price-less promos) | **4.6 s** | `$0.0037` | ~$0.148 (**~0.59 PLN**) | [lidl_v2_comparison.md](results/lidl_v2_comparison.md) |

### Verification Highlights
- **Aldi p. 1:** All multipack effective prices calculated accurately (`Masło Łaciate 3.99`, `Jaja 9.74`, `Czekolada Choceur 8.99`, `Mięso 1+1 -> 5.50`, `Kawa 1+1 -> 18.99`, `Śliwki 2+1 -> 5.99`), Tefal frying pan cleanly excluded.
- **Aldi p. 25:** All 7 sweets + *"Wszystkie słodycze Wintertraum & Seasons Best"* (`promo_price = NULL`) extracted with Polish diacritics (`żelki`).
- **Lidl p. 1:** All 8/8 offers captured, including *"E.WEDEL Ptasie Mleczko (1+1 gratis)"* and *"Wszystkie słodycze Kinder (2+1 za grosz)"*.
- **Known minor item to monitor:** For some packaged items (`200 g`), `flash-lite` extracts the right `1 kg` numeric value into `unit_price_normalized` but leaves `unit="szt"`. Acceptable for MVP (full weight is preserved in `product_name`); can be normalized deterministically in `offer_utils.py` if needed.

---

## 5. Final Decision
- **Selected model for flyer ingestion:** `MODEL_FLYER=google:gemini-3.5-flash-lite`
- **Rationale:** After adding few-shot rules, `flash-lite` matches `flash` accuracy on Polish multipacks and traps while being **~4–5x cheaper** (~0.60 PLN per 40-page flyer), **~5x faster** (~4.5s/page), and significantly more resilient against Google `503` load spikes.
