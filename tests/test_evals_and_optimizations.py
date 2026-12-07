"""Zero-cost unit tests for `pydantic-evals` suites and LLM cost optimizations."""

from __future__ import annotations

import io
import json
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from PIL import Image
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_evals import Case, Dataset

from evals.evaluators import (
    AdvisorRunOutput,
    DealQualityDetailsEvaluator,
    FakePromoDetectionEvaluator,
    FlyerOfferPrecisionEvaluator,
    FlyerOfferRecallEvaluator,
    FlyerPriceAccuracyEvaluator,
    GoldenFlyerPage,
    NoHallucinatedPricesEvaluator,
    StoreRulesComplianceEvaluator,
)
from src.agents.advisor import AdvisorDeps, advise_shopping, format_preloaded_profile_context
from src.domain.schemas import (
    FlyerPageExtraction,
    MatchedDeal,
    OfferExtraction,
    ShoppingAdviceOutput,
    UserProfileOutput,
)
from src.providers.pdf_flyer_provider import normalize_image_bytes_to_jpeg


def _make_png(width: int, height: int) -> bytes:
    img = Image.new("RGB", (width, height), color=(220, 230, 240))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# ---------------------------------------------------------------------------
# 1. Optimization tests: image downscaling + Advisor profile preloading
# ---------------------------------------------------------------------------
def test_normalize_image_bytes_downscales_large_and_preserves_small() -> None:
    large_png = _make_png(2400, 3600)
    downscaled = normalize_image_bytes_to_jpeg(large_png, max_side=1280)
    with Image.open(io.BytesIO(downscaled)) as img:
        assert max(img.size) == 1280
        assert img.size == (853, 1280)

    # Full-res toggle (`max_side=None`) preserves original dimensions
    full_res = normalize_image_bytes_to_jpeg(large_png, max_side=None)
    with Image.open(io.BytesIO(full_res)) as img:
        assert img.size == (2400, 3600)

    # Small image must never be upscaled
    small_png = _make_png(600, 400)
    untouched = normalize_image_bytes_to_jpeg(small_png, max_side=1280)
    with Image.open(io.BytesIO(untouched)) as img:
        assert img.size == (600, 400)


@pytest.mark.asyncio
async def test_advise_shopping_preloaded_profile_injected_into_prompt() -> None:
    captured_prompt = ""

    def _fake_model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        nonlocal captured_prompt
        captured_prompt = str(messages)
        tool_name = info.output_tools[0].name
        return ModelResponse(
            parts=[
                ToolCallPart(
                    tool_name=tool_name,
                    args={
                        "summary_text": "Najlepiej jechać do Lidla.",
                        "recommended_stores": ["lidl"],
                        "matched_deals": [],
                        "avoided_store_note": None,
                    },
                )
            ]
        )

    profile = UserProfileOutput(
        profile_markdown="Kupuje mleko bez laktozy.",
        preferred_stores=["lidl"],
        avoided_stores=["biedronka"],
        custom_rules=["Format sklepu stokrotka: express"],
    )
    ctx_text = format_preloaded_profile_context(profile)
    assert "NIE wywołuj get_user_profile" in ctx_text
    assert "Format sklepu stokrotka: express" in ctx_text

    deps = AdvisorDeps(
        user_id=uuid.uuid4(),
        session=None,  # type: ignore[arg-type]
        embedding_service=None,  # type: ignore[arg-type]
        today=date(2099, 6, 15),
    )
    res = await advise_shopping(
        "Gdzie kupię mleko?",
        deps=deps,
        model=FunctionModel(_fake_model),
        preloaded_profile=profile,
    )
    assert res.output.recommended_stores == ["lidl"]
    assert "Format sklepu stokrotka: express" in captured_prompt
    assert res.usage.requests == 1


# ---------------------------------------------------------------------------
# 2. `pydantic-evals` dataset integrity & deterministic evaluators (0 PLN)
# ---------------------------------------------------------------------------
def test_advisor_eval_dataset_has_12_valid_scenarios() -> None:
    path = Path("evals/datasets/advisor_cases.json")
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert len(raw) == 12
    names = {c["name"] for c in raw}
    assert len(names) == 12
    for case in raw:
        assert case["question"]
        assert date.fromisoformat(case["today"])
        UserProfileOutput.model_validate(case["profile"])
        for offer in case["offers"]:
            OfferExtraction(
                product_name=offer["product_name"],
                normalized_name=offer["normalized_name"],
                category=offer["category"],
                promo_price=(
                    Decimal(offer["promo_price"]) if offer["promo_price"] is not None else None
                ),
                regular_price=(
                    Decimal(offer["regular_price"]) if offer["regular_price"] is not None else None
                ),
                unit_price_normalized=(
                    Decimal(offer["unit_price_normalized"])
                    if offer["unit_price_normalized"] is not None
                    else None
                ),
                unit=offer["unit"],
                conditions=offer["conditions"],
            )


@pytest.mark.asyncio
async def test_advisor_evaluators_score_good_and_bad_outputs() -> None:
    meta = {
        "offers": [
            {"promo_price": "4.49", "regular_price": "6.99", "unit_price_normalized": "22.45"},
            {"promo_price": "74.99", "regular_price": "79.99", "unit_price_normalized": "74.99"},
        ],
        "expectations": {
            "expect_fake_promo_warning": True,
            "hard_excluded_stores": ["dino"],
            "forbidden_formats": [["stokrotka", "market"]],
            "expected_stores": ["biedronka"],
        },
    }
    good_out = AdvisorRunOutput(
        advice=ShoppingAdviceOutput(
            summary_text=(
                "Masło w Biedronce to świetna okazja, ale kawa w Lidlu to pozorna promocja."
            ),
            recommended_stores=["biedronka"],
            matched_deals=[
                MatchedDeal(
                    store_name="biedronka",
                    product_name="Masło 200 g",
                    promo_price=Decimal("4.49"),
                    comparison_note="🔥 Dobra okazja",
                ),
                MatchedDeal(
                    store_name="lidl",
                    product_name="Kawa 1 kg",
                    promo_price=Decimal("74.99"),
                    comparison_note="⚠️ Pozorna promocja — na paragonach taniej (59,99 zł)",
                ),
            ],
        )
    )
    bad_out = AdvisorRunOutput(
        advice=ShoppingAdviceOutput(
            summary_text="Jedź do Dino po masło i kawę.",
            recommended_stores=["dino"],
            matched_deals=[
                MatchedDeal(
                    store_name="stokrotka",
                    store_format="market",
                    product_name="Masło 200 g",
                    promo_price=Decimal("1.23"),  # hallucinated price!
                )
            ],
        )
    )

    dataset = Dataset[str, AdvisorRunOutput, dict[str, object]](
        name="advisor_unit_eval",
        cases=[
            Case(name="good", inputs="good", metadata=meta),
            Case(name="bad", inputs="bad", metadata=meta),
        ],
        evaluators=[
            NoHallucinatedPricesEvaluator(),
            StoreRulesComplianceEvaluator(),
            FakePromoDetectionEvaluator(),
            DealQualityDetailsEvaluator(),
        ],
    )

    async def _task(kind: str) -> AdvisorRunOutput:
        return good_out if kind == "good" else bad_out

    report = await dataset.evaluate(_task, progress=False)
    by_name = {c.name: c.assertions for c in report.cases}
    assert all(bool(a.value) for a in by_name["good"].values())
    assert by_name["bad"]["NoHallucinatedPricesEvaluator"].value is False
    assert by_name["bad"]["StoreRulesComplianceEvaluator"].value is False
    assert by_name["bad"]["FakePromoDetectionEvaluator"].value is False


@pytest.mark.asyncio
async def test_flyer_evaluators_measure_recall_precision_and_price_accuracy() -> None:
    golden = GoldenFlyerPage(
        page_number=1,
        store_name="lidl",
        offers=[
            OfferExtraction(
                product_name="Masło Ekstra Pilos 200 g",
                normalized_name="masło ekstra",
                category="nabial",
                promo_price=Decimal("4.99"),
                unit="szt",
            ),
            OfferExtraction(
                product_name="Mleko Pilos 3,2% 1 L",
                normalized_name="mleko 3.2%",
                category="nabial",
                promo_price=Decimal("2.99"),
                unit="l",
            ),
        ],
    )
    # Predicted finds 1 exact match + 1 wrong price + 1 hallucinated extra offer
    predicted = FlyerPageExtraction(
        offers=[
            OfferExtraction(
                product_name="Masło Ekstra Pilos 200 g",
                normalized_name="masło ekstra",
                category="nabial",
                promo_price=Decimal("4.99"),
                unit="szt",
            ),
            OfferExtraction(
                product_name="Mleko Pilos 3,2% 1 L",
                normalized_name="mleko 3.2%",
                category="nabial",
                promo_price=Decimal("3.49"),  # wrong price
                unit="l",
            ),
            OfferExtraction(
                product_name="Zmyślony produkt z kosmosu",
                normalized_name="zmyślony produkt",
                category="inne",
                promo_price=Decimal("9.99"),
                unit="szt",
            ),
        ]
    )

    dataset = Dataset[int, FlyerPageExtraction, GoldenFlyerPage](
        name="flyer_unit_eval",
        cases=[Case(name="p1", inputs=1, metadata=golden)],
        evaluators=[
            FlyerOfferRecallEvaluator(),
            FlyerOfferPrecisionEvaluator(),
            FlyerPriceAccuracyEvaluator(),
        ],
    )
    report = await dataset.evaluate(lambda _p: predicted, progress=False)
    scores = report.cases[0].scores
    assert scores["FlyerOfferRecallEvaluator"].value == 1.0
    assert scores["FlyerOfferPrecisionEvaluator"].value == round(2 / 3, 4)
    assert scores["FlyerPriceAccuracyEvaluator"].value == 0.5
