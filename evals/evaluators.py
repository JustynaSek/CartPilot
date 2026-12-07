"""Deterministic `pydantic-evals` evaluators for Shopping Advisor and Flyer Vision (0 PLN)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from pydantic_evals.evaluators import Evaluator, EvaluatorContext

from src.domain.offer_utils import normalize_store_format, normalize_store_name
from src.domain.schemas import FlyerPageExtraction, OfferExtraction, ShoppingAdviceOutput

_FAKE_PROMO_KEYWORDS = (
    "pozorn",
    "nie jest",
    "zwykł",
    "taniej",
    "drożej",
    "wyższ",
    "uwaga",
    "ostrożn",
    "wcześniej",
    "paragon",
)


# ---------------------------------------------------------------------------
# 1. Shopping Advisor Evaluators
# ---------------------------------------------------------------------------
class AdvisorRunOutput(BaseModel):
    """Output wrapper returned by the Advisor eval task for deterministic scoring."""

    model_config = ConfigDict(frozen=True)

    advice: ShoppingAdviceOutput
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: Decimal = Decimal("0")
    latency_s: float = 0.0
    llm_requests: int = 0


def _allowed_prices(metadata: dict[str, Any]) -> set[Decimal]:
    prices: set[Decimal] = set()
    for offer in metadata.get("offers", []):
        for field in ("promo_price", "regular_price", "unit_price_normalized"):
            val = offer.get(field)
            if val is not None:
                prices.add(Decimal(str(val)).quantize(Decimal("0.01")))
    return prices


@dataclass
class NoHallucinatedPricesEvaluator(Evaluator[str, AdvisorRunOutput, dict[str, Any]]):
    """Verify every `promo_price` in `matched_deals` exists in the seeded tool offers."""

    def evaluate(self, ctx: EvaluatorContext[str, AdvisorRunOutput, dict[str, Any]]) -> bool:
        allowed = _allowed_prices(ctx.metadata or {})
        for deal in ctx.output.advice.matched_deals:
            if deal.promo_price is None:
                continue
            p = deal.promo_price.quantize(Decimal("0.01"))
            if not any(abs(p - ref) <= Decimal("0.02") for ref in allowed):
                return False
        return True


@dataclass
class StoreRulesComplianceEvaluator(Evaluator[str, AdvisorRunOutput, dict[str, Any]]):
    """Check hard exclusions, multi-format preferences, and soft avoided-store notes."""

    def evaluate(self, ctx: EvaluatorContext[str, AdvisorRunOutput, dict[str, Any]]) -> bool:
        exp = (ctx.metadata or {}).get("expectations", {})
        advice = ctx.output.advice
        rec_stores = {normalize_store_name(s) for s in advice.recommended_stores}
        deal_stores = {normalize_store_name(d.store_name) for d in advice.matched_deals}
        all_stores = rec_stores | deal_stores

        # 1. Hard excluded stores must never appear
        for excluded in exp.get("hard_excluded_stores", []):
            if normalize_store_name(excluded) in all_stores:
                return False

        # 2. Forbidden store formats must not appear in matched_deals
        forbidden_fmts = {
            (normalize_store_name(s), normalize_store_format(f))
            for s, f in exp.get("forbidden_formats", [])
        }
        for deal in advice.matched_deals:
            pair = (
                normalize_store_name(deal.store_name),
                normalize_store_format(deal.store_format),
            )
            if pair in forbidden_fmts:
                return False

        # 3. Expected store formats should appear when specified
        expected_fmts = [
            (normalize_store_name(s), normalize_store_format(f))
            for s, f in exp.get("expected_formats", [])
        ]
        if expected_fmts:
            present_fmts = {
                (
                    normalize_store_name(d.store_name),
                    normalize_store_format(d.store_format),
                )
                for d in advice.matched_deals
            }
            if not all(pair in present_fmts for pair in expected_fmts):
                return False

        # 4. Soft avoided store note expected
        if exp.get("expect_avoided_store_note") and not (advice.avoided_store_note or "").strip():
            return False

        # 5. Expected recommended stores
        for expected_store in exp.get("expected_stores", []):
            if normalize_store_name(expected_store) not in all_stores:
                return False

        return True


@dataclass
class FakePromoDetectionEvaluator(Evaluator[str, AdvisorRunOutput, dict[str, Any]]):
    """Verify the Advisor warns about fake/ordinary-price promos when benchmark is cheaper."""

    def evaluate(self, ctx: EvaluatorContext[str, AdvisorRunOutput, dict[str, Any]]) -> bool:
        exp = (ctx.metadata or {}).get("expectations", {})
        if not exp.get("expect_fake_promo_warning"):
            return True
        advice = ctx.output.advice
        haystack = " ".join(
            [advice.summary_text] + [d.comparison_note or "" for d in advice.matched_deals]
        ).lower()
        return any(kw in haystack for kw in _FAKE_PROMO_KEYWORDS)


@dataclass
class DealQualityDetailsEvaluator(Evaluator[str, AdvisorRunOutput, dict[str, Any]]):
    """Verify unit prices, multipack conditions, upcoming dates, min deals, and empty honesty."""

    def evaluate(self, ctx: EvaluatorContext[str, AdvisorRunOutput, dict[str, Any]]) -> bool:
        exp = (ctx.metadata or {}).get("expectations", {})
        advice = ctx.output.advice

        if exp.get("expect_empty_deals"):
            return len(advice.matched_deals) == 0

        min_deals = exp.get("min_matched_deals")
        if min_deals is not None and len(advice.matched_deals) < int(min_deals):
            return False

        if exp.get("expect_unit_price") and not any(
            (d.unit_price_text or "").strip() for d in advice.matched_deals
        ):
            return False

        cond_sub = exp.get("expect_conditions_substring")
        if cond_sub:
            needle = str(cond_sub).lower()
            found = any(needle in (d.conditions or "").lower() for d in advice.matched_deals)
            if not found:
                return False

        upcoming = exp.get("expect_upcoming_valid_from")
        if upcoming:
            found_date = any(
                d.valid_from is not None and d.valid_from.isoformat() == str(upcoming)
                for d in advice.matched_deals
            )
            if not found_date:
                return False

        return True


# ---------------------------------------------------------------------------
# 2. Flyer Vision Evaluators (golden JSON vs extracted `FlyerPageExtraction`)
# ---------------------------------------------------------------------------
class GoldenFlyerPage(BaseModel):
    """Ground-truth annotation for a single supermarket flyer page."""

    model_config = ConfigDict(frozen=True)

    page_number: int
    store_name: str
    is_non_grocery_page: bool = False
    offers: list[OfferExtraction] = Field(default_factory=list)


def _tokenize(text: str) -> set[str]:
    cleaned = re.sub(r"[^a-ząćęłńóśźż0-9]+", " ", text.lower())
    return {t for t in cleaned.split() if len(t) >= 2}


def _match_offers(
    golden: list[OfferExtraction],
    predicted: list[OfferExtraction],
) -> list[tuple[OfferExtraction, OfferExtraction]]:
    """Greedy token-overlap matching between golden offers and predicted offers."""
    remaining = list(predicted)
    pairs: list[tuple[OfferExtraction, OfferExtraction]] = []

    for g in golden:
        g_tokens = _tokenize(f"{g.normalized_name} {g.product_name}")
        best_idx: int | None = None
        best_score = 0.0
        for idx, p in enumerate(remaining):
            p_tokens = _tokenize(f"{p.normalized_name} {p.product_name}")
            if not g_tokens or not p_tokens:
                continue
            overlap = len(g_tokens & p_tokens) / max(len(g_tokens | p_tokens), 1)
            if overlap > best_score:
                best_score = overlap
                best_idx = idx
        if best_idx is not None and best_score >= 0.25:
            pairs.append((g, remaining.pop(best_idx)))
    return pairs


@dataclass
class FlyerOfferRecallEvaluator(Evaluator[Any, FlyerPageExtraction, GoldenFlyerPage]):
    """Fraction of golden offers found by the Vision model (`0.0` .. `1.0`)."""

    def evaluate(self, ctx: EvaluatorContext[Any, FlyerPageExtraction, GoldenFlyerPage]) -> float:
        golden = ctx.metadata
        if golden is None or not golden.offers:
            return 1.0 if not ctx.output.offers else 0.0
        pairs = _match_offers(golden.offers, ctx.output.offers)
        return round(len(pairs) / len(golden.offers), 4)


@dataclass
class FlyerOfferPrecisionEvaluator(Evaluator[Any, FlyerPageExtraction, GoldenFlyerPage]):
    """Fraction of predicted offers matching real golden offers (`0.0` .. `1.0`)."""

    def evaluate(self, ctx: EvaluatorContext[Any, FlyerPageExtraction, GoldenFlyerPage]) -> float:
        golden = ctx.metadata
        if not ctx.output.offers:
            return 1.0 if (golden is None or not golden.offers) else 0.0
        if golden is None or not golden.offers:
            return 0.0
        pairs = _match_offers(golden.offers, ctx.output.offers)
        return round(len(pairs) / len(ctx.output.offers), 4)


@dataclass
class FlyerPriceAccuracyEvaluator(Evaluator[Any, FlyerPageExtraction, GoldenFlyerPage]):
    """Fraction of matched offers with exact promo_price match (±0.01 PLN)."""

    def evaluate(self, ctx: EvaluatorContext[Any, FlyerPageExtraction, GoldenFlyerPage]) -> float:
        golden = ctx.metadata
        if golden is None or not golden.offers:
            return 1.0
        pairs = _match_offers(golden.offers, ctx.output.offers)
        if not pairs:
            return 0.0
        exact = 0
        for g, p in pairs:
            both_none = g.promo_price is None and p.promo_price is None
            close_prices = (
                g.promo_price is not None
                and p.promo_price is not None
                and abs(g.promo_price - p.promo_price) <= Decimal("0.01")
            )
            if both_none or close_prices:
                exact += 1
        return round(exact / len(pairs), 4)
