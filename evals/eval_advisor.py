"""Manual `pydantic-evals` benchmark for the Shopping Advisor (BEFORE vs AFTER optimization).

NEVER invoked by pytest (makes real paid Gemini API calls). Run explicitly with user approval:
    uv run python evals/eval_advisor.py --mode compare --out evals/results/advisor_eval_report.md
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import time
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic_evals import Case, Dataset
from sqlalchemy.ext.asyncio import async_sessionmaker

from evals.evaluators import (
    AdvisorRunOutput,
    DealQualityDetailsEvaluator,
    FakePromoDetectionEvaluator,
    NoHallucinatedPricesEvaluator,
    StoreRulesComplianceEvaluator,
)
from src.agents.advisor import AdvisorDeps, advise_shopping
from src.core.config import get_settings
from src.core.database import create_engine
from src.core.models_registry import resolve_model
from src.db.models import User
from src.db.repositories import (
    OfferRepository,
    PriceBenchmarkRepository,
    PriceObservation,
    ProfileRepository,
)
from src.domain.offer_utils import resolve_offer
from src.domain.schemas import OfferExtraction, UserProfileOutput
from src.services.embeddings import EmbeddingService
from src.services.telemetry import describe_model, resolve_cost_usd

_DEFAULT_DATASET = Path("evals/datasets/advisor_cases.json")
_USD_TO_PLN = Decimal("4.00")


async def _run_case_against_rolled_back_db(
    case_data: dict[str, Any],
    *,
    preload_profile: bool,
    model_override: str | None,
) -> AdvisorRunOutput:
    settings = get_settings()
    engine = create_engine()
    conn = await engine.connect()
    trans = await conn.begin()
    factory = async_sessionmaker(bind=conn, expire_on_commit=False, autoflush=False)
    try:
        async with factory() as session:
            user = User(
                telegram_id=int(uuid.uuid4().int % 1_000_000_000),
                display_name="Eval User",
                is_active=True,
            )
            session.add(user)
            await session.flush()

            prof = UserProfileOutput.model_validate(case_data["profile"])
            await ProfileRepository(session).save_profile(user.id, prof, reset_counter=False)

            ref_today = date.fromisoformat(case_data["today"])
            resolved_offers = []
            for raw_o in case_data.get("offers", []):
                extraction = OfferExtraction(
                    product_name=raw_o["product_name"],
                    normalized_name=raw_o["normalized_name"],
                    category=raw_o["category"],
                    promo_price=(
                        Decimal(raw_o["promo_price"])
                        if raw_o.get("promo_price") is not None
                        else None
                    ),
                    regular_price=(
                        Decimal(raw_o["regular_price"])
                        if raw_o.get("regular_price") is not None
                        else None
                    ),
                    unit_price_normalized=(
                        Decimal(raw_o["unit_price_normalized"])
                        if raw_o.get("unit_price_normalized") is not None
                        else None
                    ),
                    unit=raw_o.get("unit", "szt"),
                    conditions=raw_o.get("conditions"),
                    valid_from=date.fromisoformat(raw_o["valid_from"]),
                    valid_to=date.fromisoformat(raw_o["valid_to"]),
                )
                resolved_offers.append(
                    resolve_offer(
                        extraction,
                        store_name=raw_o["store_name"],
                        store_format=raw_o.get("store_format", ""),
                        default_valid_from=extraction.valid_from or ref_today,
                        default_valid_to=extraction.valid_to or ref_today,
                    )
                )
            if resolved_offers:
                await OfferRepository(session).upsert_offers(resolved_offers)

            observations = [
                PriceObservation(
                    normalized_name=b["normalized_name"],
                    store_name=b["store_name"],
                    store_format=b.get("store_format", ""),
                    source_type=b["source_type"],
                    unit=b.get("unit", "szt"),
                    price=Decimal(b["price"]),
                    observed_at=date.fromisoformat(b["observed_at"]),
                )
                for b in case_data.get("benchmarks", [])
            ]
            if observations:
                await PriceBenchmarkRepository(session).record_observations(observations)

            # Use text fallback (embeddings disabled) so eval focuses purely on Advisor LLM quality
            eval_settings = settings.model_copy(update={"embeddings_enabled": False})
            deps = AdvisorDeps(
                user_id=user.id,
                session=session,
                embedding_service=EmbeddingService(eval_settings),
                today=ref_today,
            )
            model = resolve_model(model_override, tier="reasoning", settings=eval_settings)

            started = time.perf_counter()
            result = await advise_shopping(
                case_data["question"],
                deps=deps,
                model=model,
                preloaded_profile=prof if preload_profile else None,
            )
            elapsed = time.perf_counter() - started
            usage = result.usage
            tok_in = usage.input_tokens or 0
            tok_out = usage.output_tokens or 0
            cost_usd = resolve_cost_usd(
                usage.cost,
                model_name=describe_model(model),
                tokens_in=tok_in,
                tokens_out=tok_out,
            )

            return AdvisorRunOutput(
                advice=result.output,
                tokens_in=tok_in,
                tokens_out=tok_out,
                cost_usd=cost_usd,
                latency_s=round(elapsed, 2),
                llm_requests=usage.requests or 0,
            )
    finally:
        await trans.rollback()
        await conn.close()
        await engine.dispose()


async def run_suite(
    raw_cases: list[dict[str, Any]],
    *,
    preload_profile: bool,
    model_override: str | None,
) -> dict[str, Any]:
    cases_by_question = {c["question"]: c for c in raw_cases}
    dataset = Dataset[str, AdvisorRunOutput, dict[str, Any]](
        name="advisor_eval",
        cases=[
            Case(name=c["name"], inputs=c["question"], metadata=c)
            for c in raw_cases
        ],
        evaluators=[
            NoHallucinatedPricesEvaluator(),
            StoreRulesComplianceEvaluator(),
            FakePromoDetectionEvaluator(),
            DealQualityDetailsEvaluator(),
        ],
    )

    async def _task(question: str) -> AdvisorRunOutput:
        return await _run_case_against_rolled_back_db(
            cases_by_question[question],
            preload_profile=preload_profile,
            model_override=model_override,
        )

    report = await dataset.evaluate(
        _task,
        name="advisor_preloaded" if preload_profile else "advisor_tool_call",
        max_concurrency=2,
        progress=True,
    )
    report.print(include_input=False, include_output=False)

    total_cost_usd = sum((c.output.cost_usd for c in report.cases), Decimal("0"))
    total_tokens_in = sum(c.output.tokens_in for c in report.cases)
    total_tokens_out = sum(c.output.tokens_out for c in report.cases)
    avg_latency = (
        sum(c.output.latency_s for c in report.cases) / max(len(report.cases), 1)
    )
    avg_requests = (
        sum(c.output.llm_requests for c in report.cases) / max(len(report.cases), 1)
    )
    pass_count = sum(
        1
        for c in report.cases
        if all(bool(ev.value) for ev in c.assertions.values())
    )
    return {
        "mode": "preloaded_profile" if preload_profile else "tool_call_baseline",
        "cases_passed": pass_count,
        "cases_total": len(report.cases),
        "tokens_in": total_tokens_in,
        "tokens_out": total_tokens_out,
        "cost_usd": total_cost_usd,
        "cost_pln": total_cost_usd * _USD_TO_PLN,
        "avg_latency_s": round(avg_latency, 2),
        "avg_llm_requests": round(avg_requests, 2),
    }


def _render_markdown(summaries: list[dict[str, Any]]) -> str:
    lines = [
        "# Shopping Advisor Evaluation Report (`pydantic-evals`)",
        "",
        "| Mode | Pass Rate | Avg LLM Turns | Tokens In | Tokens Out | Cost (PLN) | Avg Latency |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for s in summaries:
        lines.append(
            f"| `{s['mode']}` | {s['cases_passed']}/{s['cases_total']} | "
            f"{s['avg_llm_requests']} | {s['tokens_in']:,} | {s['tokens_out']:,} | "
            f"{s['cost_pln']:.4f} zł | {s['avg_latency_s']} s |"
        )
    return "\n".join(lines) + "\n"


async def _main(args: argparse.Namespace, raw_cases: list[dict[str, Any]]) -> str:
    settings = get_settings()
    if settings.gemini_api_key is not None and "GEMINI_API_KEY" not in os.environ:
        os.environ["GEMINI_API_KEY"] = settings.gemini_api_key.get_secret_value()

    summaries: list[dict[str, Any]] = []
    if args.mode in ("tool-call", "compare"):
        summaries.append(
            await run_suite(raw_cases, preload_profile=False, model_override=args.model)
        )
    if args.mode in ("preloaded", "compare"):
        summaries.append(
            await run_suite(raw_cases, preload_profile=True, model_override=args.model)
        )

    return _render_markdown(summaries)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run pydantic-evals suite for Shopping Advisor.")
    parser.add_argument("--dataset", default=str(_DEFAULT_DATASET))
    parser.add_argument(
        "--mode",
        choices=["tool-call", "preloaded", "compare"],
        default="compare",
    )
    parser.add_argument("--model", default=None, help="Optional reasoning model override")
    parser.add_argument("--limit", type=int, default=None, help="Run only first N cases")
    parser.add_argument("--out", default=None, help="Optional Markdown report output path")
    args = parser.parse_args()

    raw_cases = json.loads(Path(args.dataset).read_text(encoding="utf-8"))
    if args.limit:
        raw_cases = raw_cases[: args.limit]

    md = asyncio.run(_main(args, raw_cases))
    print("\n" + md)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(md, encoding="utf-8")
        print(f"Saved report to {out_path}")


if __name__ == "__main__":
    main()
