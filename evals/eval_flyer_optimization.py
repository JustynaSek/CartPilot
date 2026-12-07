"""Manual `pydantic-evals` flyer Vision benchmark: draft golden JSON + image resize comparison.

NEVER invoked by pytest (makes real paid Gemini API calls). Run explicitly with user approval:
    # Step 1: Generate draft golden JSON with strongest model for human review (~0.20 PLN):
    uv run python evals/eval_flyer_optimization.py draft local_flyers/lidl.pdf \
        --store lidl --pages 1,4,8 --out evals/datasets/lidl_golden.json

    # Step 2: Compare full-res vs 1280px vs 1024px against reviewed golden JSON:
    uv run python evals/eval_flyer_optimization.py benchmark local_flyers/lidl.pdf \
        --golden evals/datasets/lidl_golden.json --sizes 0,1280,1024 \
        --out evals/results/flyer_resize_report.md
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import time
from datetime import date
from decimal import Decimal
from pathlib import Path

from pydantic_evals import Case, Dataset

from evals.evaluators import (
    FlyerOfferPrecisionEvaluator,
    FlyerOfferRecallEvaluator,
    FlyerPriceAccuracyEvaluator,
    GoldenFlyerPage,
)
from src.agents.flyer_vision import MediaResolutionLevel, extract_flyer_page
from src.core.config import get_settings
from src.domain.offer_utils import normalize_store_name
from src.domain.schemas import FlyerPageExtraction
from src.providers.pdf_flyer_provider import render_pdf_pages_to_jpeg
from src.services.telemetry import describe_model, resolve_cost_usd

_USD_TO_PLN = Decimal("4.00")


def _parse_pages(spec: str) -> list[int]:
    pages: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", maxsplit=1)
            pages.extend(range(int(a), int(b) + 1))
        else:
            pages.append(int(part))
    return pages


async def _generate_draft(
    *,
    pdf_bytes: bytes,
    store_name: str,
    page_nums: list[int],
    model: str,
) -> tuple[list[dict[str, object]], Decimal]:
    rendered = render_pdf_pages_to_jpeg(pdf_bytes, dpi=150, page_numbers=page_nums, max_side=None)
    golden_pages: list[dict[str, object]] = []
    total_cost = Decimal("0")
    for page_num, img_bytes in rendered:
        res = await extract_flyer_page(
            img_bytes,
            store_name=store_name,
            page_number=page_num,
            reference_year=date.today().year,
            media_type="image/jpeg",
            model=model,
        )
        total_cost += resolve_cost_usd(
            res.usage.cost,
            model_name=describe_model(model),
            tokens_in=res.usage.input_tokens or 0,
            tokens_out=res.usage.output_tokens or 0,
        )
        golden = GoldenFlyerPage(
            page_number=page_num,
            store_name=store_name,
            is_non_grocery_page=res.output.is_non_grocery_page,
            offers=res.output.offers,
        )
        golden_pages.append(golden.model_dump(mode="json"))
        print(f"  page {page_num}: {len(res.output.offers)} offers drafted")
    return golden_pages, total_cost


async def _benchmark_sizes(
    *,
    pdf_bytes: bytes,
    golden_pages: list[GoldenFlyerPage],
    sizes: list[int],
    quality: int,
    model: str,
) -> str:
    page_nums = [g.page_number for g in golden_pages]
    rows: list[str] = [
        "# Flyer Vision Image Resize Evaluation (`pydantic-evals`)",
        "",
        f"Model: `{model}` | Pages: `{page_nums}` | JPEG quality: `{quality}`",
        "",
        "| `max_side` | Avg KB/page | Recall | Precision | Price Acc | Tokens In | Cost (PLN) | Avg Latency |",  # noqa: E501
        "| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    detail_sections: list[str] = []

    for size in sizes:
        max_side = None if size <= 0 else size
        rendered = dict(
            render_pdf_pages_to_jpeg(
                pdf_bytes,
                dpi=150,
                page_numbers=page_nums,
                max_side=max_side,
                jpeg_quality=quality,
            )
        )
        avg_kb = sum(len(b) for b in rendered.values()) / max(len(rendered), 1) / 1024.0
        cost_acc = Decimal("0")
        tok_in_acc = 0
        lat_acc = 0.0
        extracted_by_page: dict[int, FlyerPageExtraction] = {}

        dataset = Dataset[int, FlyerPageExtraction, GoldenFlyerPage](
            name=f"flyer_resize_{max_side or 'full'}",
            cases=[
                Case(name=f"page_{g.page_number}", inputs=g.page_number, metadata=g)
                for g in golden_pages
            ],
            evaluators=[
                FlyerOfferRecallEvaluator(),
                FlyerOfferPrecisionEvaluator(),
                FlyerPriceAccuracyEvaluator(),
            ],
        )

        by_num = {g.page_number: g for g in golden_pages}

        async def _task(
            p_num: int,
            *,
            _rendered: dict[int, bytes] = rendered,
            _by_num: dict[int, GoldenFlyerPage] = by_num,
            _extracted: dict[int, FlyerPageExtraction] = extracted_by_page,
        ) -> FlyerPageExtraction:
            nonlocal cost_acc, tok_in_acc, lat_acc
            started = time.perf_counter()
            res = await extract_flyer_page(
                _rendered[p_num],
                store_name=_by_num[p_num].store_name,
                page_number=p_num,
                reference_year=date.today().year,
                media_type="image/jpeg",
                model=model,
            )
            lat_acc += time.perf_counter() - started
            tok_in = res.usage.input_tokens or 0
            tok_out = res.usage.output_tokens or 0
            tok_in_acc += tok_in
            cost_acc += resolve_cost_usd(
                res.usage.cost,
                model_name=describe_model(model),
                tokens_in=tok_in,
                tokens_out=tok_out,
            )
            _extracted[p_num] = res.output
            return res.output

        report = await dataset.evaluate(
            _task,
            name=f"max_side={max_side or 'full'}",
            max_concurrency=2,
            progress=True,
        )
        avgs = report.averages()
        scores = avgs.scores if avgs else {}
        recall = scores.get("FlyerOfferRecallEvaluator", 0.0)
        precision = scores.get("FlyerOfferPrecisionEvaluator", 0.0)
        price_acc = scores.get("FlyerPriceAccuracyEvaluator", 0.0)
        avg_lat = lat_acc / max(len(golden_pages), 1)
        label = "full" if max_side is None else f"{max_side}px"
        cost_pln = cost_acc * _USD_TO_PLN
        rows.append(
            f"| `{label}` | {avg_kb:.0f} KB | {recall:.1%} | {precision:.1%} | "
            f"{price_acc:.1%} | {tok_in_acc:,} | {cost_pln:.4f} zł | {avg_lat:.2f} s |"
        )
        detail_lines = [f"\n## Extracted variants & offers — `{label}` (`{avg_kb:.0f} KB/page`)"]
        for p_num in page_nums:
            page_out = extracted_by_page.get(p_num)
            if not page_out:
                continue
            detail_lines.append(f"\n### Page {p_num} ({len(page_out.offers)} offers)")
            for o in page_out.offers:
                price_s = f"{o.promo_price:.2f} zł" if o.promo_price is not None else "brak ceny"
                unit_s = (
                    f" ({o.unit_price_normalized:.2f}/{o.unit})"
                    if o.unit_price_normalized is not None
                    else ""
                )
                cond_s = f" [{o.conditions}]" if o.conditions else ""
                detail_lines.append(f"- {o.product_name} — **{price_s}**{unit_s}{cond_s}")
        detail_sections.append("\n".join(detail_lines))

    return "\n".join(rows) + "\n" + "\n".join(detail_sections) + "\n"


async def _benchmark_resolutions(
    *,
    pdf_bytes: bytes,
    golden_pages: list[GoldenFlyerPage],
    resolutions: list[MediaResolutionLevel | None],
    model: str,
) -> str:
    page_nums = [g.page_number for g in golden_pages]
    rendered = dict(
        render_pdf_pages_to_jpeg(pdf_bytes, dpi=150, page_numbers=page_nums, max_side=1536)
    )
    rows: list[str] = [
        "# Flyer Vision `media_resolution` Evaluation (`pydantic-evals`)",
        "",
        f"Model: `{model}` | Pages: `{page_nums}` | `max_side=1536`",
        "",
        "| `media_resolution` | Recall | Precision | Price Acc | Tokens In | Tokens Out | Cost (PLN) | Avg Latency |",  # noqa: E501
        "| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    detail_sections: list[str] = []
    by_num = {g.page_number: g for g in golden_pages}

    for res_level in resolutions:
        label = res_level or "default"
        cost_acc = Decimal("0")
        tok_in_acc = 0
        tok_out_acc = 0
        lat_acc = 0.0
        extracted_by_page: dict[int, FlyerPageExtraction] = {}

        dataset = Dataset[int, FlyerPageExtraction, GoldenFlyerPage](
            name=f"flyer_res_{label}",
            cases=[
                Case(name=f"page_{g.page_number}", inputs=g.page_number, metadata=g)
                for g in golden_pages
            ],
            evaluators=[
                FlyerOfferRecallEvaluator(),
                FlyerOfferPrecisionEvaluator(),
                FlyerPriceAccuracyEvaluator(),
            ],
        )

        async def _task(
            p_num: int,
            *,
            _res_level: MediaResolutionLevel | None = res_level,
            _extracted: dict[int, FlyerPageExtraction] = extracted_by_page,
        ) -> FlyerPageExtraction:
            nonlocal cost_acc, tok_in_acc, tok_out_acc, lat_acc
            started = time.perf_counter()
            res = await extract_flyer_page(
                rendered[p_num],
                store_name=by_num[p_num].store_name,
                page_number=p_num,
                reference_year=date.today().year,
                media_type="image/jpeg",
                model=model,
                media_resolution=_res_level,
            )
            lat_acc += time.perf_counter() - started
            tok_in = res.usage.input_tokens or 0
            tok_out = res.usage.output_tokens or 0
            tok_in_acc += tok_in
            tok_out_acc += tok_out
            cost_acc += resolve_cost_usd(
                res.usage.cost,
                model_name=describe_model(model),
                tokens_in=tok_in,
                tokens_out=tok_out,
            )
            _extracted[p_num] = res.output
            return res.output

        report = await dataset.evaluate(
            _task,
            name=f"media_resolution={label}",
            max_concurrency=2,
            progress=True,
        )
        avgs = report.averages()
        scores = avgs.scores if avgs else {}
        recall = scores.get("FlyerOfferRecallEvaluator", 0.0)
        precision = scores.get("FlyerOfferPrecisionEvaluator", 0.0)
        price_acc = scores.get("FlyerPriceAccuracyEvaluator", 0.0)
        avg_lat = lat_acc / max(len(golden_pages), 1)
        cost_pln = cost_acc * _USD_TO_PLN
        rows.append(
            f"| `{label}` | {recall:.1%} | {precision:.1%} | {price_acc:.1%} | "
            f"{tok_in_acc:,} | {tok_out_acc:,} | {cost_pln:.4f} zł | {avg_lat:.2f} s |"
        )
        detail_lines = [f"\n## Extracted variants & offers — `media_resolution={label}`"]
        for p_num in page_nums:
            page_out = extracted_by_page.get(p_num)
            if not page_out:
                continue
            detail_lines.append(f"\n### Page {p_num} ({len(page_out.offers)} offers)")
            for o in page_out.offers:
                price_s = f"{o.promo_price:.2f} zł" if o.promo_price is not None else "brak ceny"
                cond_s = f" [{o.conditions}]" if o.conditions else ""
                detail_lines.append(f"- {o.product_name} — **{price_s}**{cond_s}")
        detail_sections.append("\n".join(detail_lines))

    return "\n".join(rows) + "\n" + "\n".join(detail_sections) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Flyer Vision golden dataset & resize evals.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_draft = sub.add_parser("draft", help="Generate draft golden JSON using strongest model.")
    p_draft.add_argument("pdf_path")
    p_draft.add_argument("--store", required=True)
    p_draft.add_argument("--pages", required=True, help="e.g. '1,4,8'")
    p_draft.add_argument("--out", required=True)
    p_draft.add_argument("--model", default=None)

    p_bench = sub.add_parser("benchmark", help="Benchmark resize settings vs golden JSON.")
    p_bench.add_argument("pdf_path")
    p_bench.add_argument("--golden", required=True)
    p_bench.add_argument("--sizes", default="0,1536,1280,1024", help="0 = full res")
    p_bench.add_argument("--quality", type=int, default=82, help="JPEG quality (default: 82)")
    p_bench.add_argument("--model", default=None)
    p_bench.add_argument("--out", default=None)

    p_res = sub.add_parser("resolution", help="Benchmark Gemini media_resolution levels.")
    p_res.add_argument("pdf_path")
    p_res.add_argument("--golden", required=True)
    p_res.add_argument("--resolutions", default="low,medium,high")
    p_res.add_argument("--model", default=None)
    p_res.add_argument("--out", default=None)

    args = parser.parse_args()
    settings = get_settings()
    if settings.gemini_api_key is not None and "GEMINI_API_KEY" not in os.environ:
        os.environ["GEMINI_API_KEY"] = settings.gemini_api_key.get_secret_value()

    pdf_bytes = Path(args.pdf_path).read_bytes()
    if args.cmd == "draft":
        model = args.model or settings.model_reasoning
        golden_pages, total_cost = asyncio.run(
            _generate_draft(
                pdf_bytes=pdf_bytes,
                store_name=normalize_store_name(args.store),
                page_nums=_parse_pages(args.pages),
                model=model,
            )
        )
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(golden_pages, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        print(
            f"Draft golden dataset saved to {out_path} "
            f"(model={model}, cost~{total_cost * _USD_TO_PLN:.3f} PLN). Please review & correct!"
        )
    elif args.cmd == "benchmark":
        golden_raw = json.loads(Path(args.golden).read_text(encoding="utf-8"))
        golden_pages = [GoldenFlyerPage.model_validate(item) for item in golden_raw]
        sizes = [int(s.strip()) for s in args.sizes.split(",") if s.strip()]
        model = args.model or settings.model_flyer or settings.model_fast
        md = asyncio.run(
            _benchmark_sizes(
                pdf_bytes=pdf_bytes,
                golden_pages=golden_pages,
                sizes=sizes,
                quality=args.quality,
                model=model,
            )
        )
        print("\n" + md)
        if args.out:
            out_path = Path(args.out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(md, encoding="utf-8")
            print(f"Saved report to {out_path}")
    else:
        golden_raw = json.loads(Path(args.golden).read_text(encoding="utf-8"))
        golden_pages = [GoldenFlyerPage.model_validate(item) for item in golden_raw]
        resolutions: list[MediaResolutionLevel | None] = [
            None if r.strip() == "default" else r.strip()  # type: ignore[misc]
            for r in args.resolutions.split(",")
            if r.strip()
        ]
        model = args.model or settings.model_flyer or settings.model_fast
        md = asyncio.run(
            _benchmark_resolutions(
                pdf_bytes=pdf_bytes,
                golden_pages=golden_pages,
                resolutions=resolutions,
                model=model,
            )
        )
        print("\n" + md)
        if args.out:
            out_path = Path(args.out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(md, encoding="utf-8")
            print(f"Saved report to {out_path}")


if __name__ == "__main__":
    main()
