"""Side-by-side manual evaluation script for comparing Vision models on real flyer PDF pages.

NEVER run automatically by pytest — invoke explicitly when evaluating models on local flyers:
    uv run python evals/eval_flyers.py local_flyers/lidl.pdf --store lidl --pages 1,4,12 \
        --models google:gemini-3.5-flash-lite,google:gemini-3.5-flash
"""

import argparse
import asyncio
import os
import time
from datetime import date
from decimal import Decimal
from pathlib import Path

from src.agents.flyer_vision import extract_flyer_page
from src.core.config import get_settings
from src.domain.offer_utils import normalize_store_name
from src.domain.schemas import FlyerPageExtraction
from src.providers.pdf_flyer_provider import render_pdf_pages_to_jpeg
from src.services.telemetry import TRANSIENT_MODEL_ERRORS, resolve_cost_usd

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


async def _eval_model(
    model_name: str,
    rendered_pages: list[tuple[int, bytes]],
    *,
    store_name: str,
    reference_year: int,
) -> dict[str, object]:
    total_cost = Decimal("0.000000")
    total_latency_s = 0.0
    cover_from: date | None = None
    cover_to: date | None = None
    page_results: list[tuple[int, FlyerPageExtraction, Decimal, float]] = []

    for idx, (page_num, img_bytes) in enumerate(rendered_pages):
        started = time.perf_counter()
        attempt = 0
        out: FlyerPageExtraction
        cost = Decimal("0.000000")
        while True:
            try:
                res = await asyncio.wait_for(
                    extract_flyer_page(
                        img_bytes,
                        store_name=store_name,
                        page_number=page_num,
                        reference_year=reference_year,
                        default_valid_from=cover_from if idx > 0 else None,
                        default_valid_to=cover_to if idx > 0 else None,
                        media_type="image/jpeg",
                        model=model_name,
                    ),
                    timeout=90,
                )
                out = res.output
                usage = res.usage
                cost = resolve_cost_usd(
                    usage.cost,
                    model_name=model_name,
                    tokens_in=int(usage.input_tokens or 0),
                    tokens_out=int(usage.output_tokens or 0),
                )
                break
            except TRANSIENT_MODEL_ERRORS as exc:
                if attempt >= 3:
                    out = FlyerPageExtraction(
                        notes=f"ERROR ({type(exc).__name__}): {str(exc)[:200]}"
                    )
                    break
                delay = 2.0 * (2**attempt)
                attempt += 1
                print(f"    [retry {attempt}/3 after {type(exc).__name__}] waiting {delay:.0f}s...")
                await asyncio.sleep(delay)
            except Exception as exc:  # noqa: BLE001
                out = FlyerPageExtraction(notes=f"ERROR ({type(exc).__name__}): {str(exc)[:200]}")
                break
        elapsed = time.perf_counter() - started
        if idx == 0:
            cover_from = out.page_valid_from
            cover_to = out.page_valid_to

        total_cost += cost
        total_latency_s += elapsed
        page_results.append((page_num, out, cost, elapsed))

    total_offers = sum(len(out.offers) for _, out, _, _ in page_results)
    return {
        "model": model_name,
        "total_offers": total_offers,
        "total_cost_usd": total_cost,
        "total_latency_s": total_latency_s,
        "pages": page_results,
    }


def _render_markdown_report(
    *,
    pdf_name: str,
    store_name: str,
    page_numbers: list[int],
    runs: list[dict[str, object]],
) -> str:
    lines = [
        f"# Ewaluacja gazetek Vision — `{store_name}` (`{pdf_name}`)",
        "",
        f"Testowane strony: `{', '.join(str(p) for p in page_numbers)}` ({len(page_numbers)} str.)",
        "",
        "## 1. Podsumowanie kosztów i szybkości",
        "",
        "| Model | Oferty | Czas łączny | Koszt testu (USD) | Szac. 40 stron (USD / PLN) |",
        "|---|---:|---:|---:|---:|",
    ]

    page_count = max(len(page_numbers), 1)
    for run in runs:
        cost: Decimal = run["total_cost_usd"]  # type: ignore[assignment]
        est_40_usd = (cost / page_count) * 40
        est_40_pln = est_40_usd * _USD_TO_PLN
        lines.append(
            f"| `{run['model']}` | {run['total_offers']} | {run['total_latency_s']:.1f} s | "
            f"${cost:.4f} | ${est_40_usd:.3f} (~{est_40_pln:.2f} PLN) |"
        )

    lines.extend(
        [
            "",
            "## 2. Checklista ręcznej oceny (otwórz PDF obok raportu)",
            "- [ ] **Kompletność:** czy model nie pominął produktów w rogach strony?",
            "- [ ] **Warunki promocji:** czy dobrze odczytał *Lidl Plus / Moja Biedronka / 2+1*?",
            "- [ ] **Jednostki i ceny/kg:** czy odróżnił cenę za 100 g od ceny za 1 kg?",
            "- [ ] **Filtr niespożywki:** czy pominął narzędzia/odzież/AGD?",
            "",
            "## 3. Szczegółowe wyniki per model i strona",
            "",
        ]
    )

    for run in runs:
        lines.append(f"### Model: `{run['model']}`")
        page_results: list[tuple[int, FlyerPageExtraction, Decimal, float]] = run["pages"]  # type: ignore[assignment]
        for page_num, out, cost, elapsed in page_results:
            flag = " *(pominięta jako niespożywcza)*" if out.is_non_grocery_page else ""
            lines.append(
                f"\n#### Strona {page_num}{flag} — {len(out.offers)} ofert | "
                f"{elapsed:.1f}s | ${cost:.4f} | "
                f"daty: `{out.page_valid_from}`..`{out.page_valid_to}`"
            )
            if not out.offers:
                lines.append("\n_Brak ofert spożywczych._")
                continue
            lines.extend(
                [
                    "",
                    "| Produkt | Znormalizowana | Kat. | Promo | Reg. | "
                    "Cena/jedn. | Warunki | Daty |",
                    "|---|---|---|---:|---:|---:|---|---|",
                ]
            )
            for o in out.offers:
                promo = f"**{o.promo_price:.2f}**" if o.promo_price is not None else "—"
                reg = f"{o.regular_price:.2f}" if o.regular_price is not None else "—"
                unit_p = (
                    f"{o.unit_price_normalized:.2f}/{o.unit}"
                    if o.unit_price_normalized is not None
                    else f"—/{o.unit}"
                )
                cond = (o.conditions or "—").replace("|", "/")
                dates = (
                    f"{o.valid_from or '—'}..{o.valid_to or '—'}"
                    if (o.valid_from or o.valid_to)
                    else "strona"
                )
                safe_name = o.product_name.replace("|", "/")
                lines.append(
                    f"| {safe_name} | {o.normalized_name} | `{o.category}` | "
                    f"{promo} | {reg} | {unit_p} | {cond} | {dates} |"
                )
        lines.append("")

    return "\n".join(lines)


async def _run_eval(
    *,
    pdf_bytes: bytes,
    pdf_name: str,
    store_name: str,
    page_numbers: list[int],
    models: list[str],
    dpi: int,
) -> str:
    settings = get_settings()
    if settings.gemini_api_key is not None and "GEMINI_API_KEY" not in os.environ:
        os.environ["GEMINI_API_KEY"] = settings.gemini_api_key.get_secret_value()
    os.environ["PYDANTIC_AI_NO_BANNER"] = "1"

    print(f"Rendering pages {page_numbers} of {pdf_name} at {dpi} DPI...")
    rendered = await asyncio.to_thread(
        render_pdf_pages_to_jpeg,
        pdf_bytes,
        dpi=dpi,
        page_numbers=page_numbers,
    )

    runs: list[dict[str, object]] = []
    for model_name in models:
        print(f"Evaluating {model_name} on {len(rendered)} pages...")
        run = await _eval_model(
            model_name,
            rendered,
            store_name=store_name,
            reference_year=date.today().year,
        )
        runs.append(run)
        print(
            f"  -> {run['total_offers']} offers, {run['total_latency_s']:.1f}s, "
            f"${run['total_cost_usd']:.4f}"
        )

    return _render_markdown_report(
        pdf_name=pdf_name,
        store_name=store_name,
        page_numbers=[p for p, _ in rendered],
        runs=runs,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare Vision models on selected flyer pages.")
    parser.add_argument("pdf_path", help="Path to local PDF flyer (e.g. local_flyers/lidl.pdf)")
    parser.add_argument("--store", help="Store name (e.g. lidl, biedronka, aldi)")
    parser.add_argument("--pages", default="1,2,3", help="1-based page list, e.g. '1,4,12'")
    parser.add_argument(
        "--models",
        default="google:gemini-3.5-flash-lite,google:gemini-3.5-flash",
        help="Comma-separated PydanticAI model strings to compare",
    )
    parser.add_argument("--dpi", type=int, default=150, help="Render DPI (default: 150)")
    args = parser.parse_args()

    pdf_path = Path(args.pdf_path)
    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF not found: {pdf_path}")

    store_name = normalize_store_name(args.store or pdf_path.stem)
    report = asyncio.run(
        _run_eval(
            pdf_bytes=pdf_path.read_bytes(),
            pdf_name=pdf_path.name,
            store_name=store_name,
            page_numbers=_parse_pages(args.pages),
            models=[m.strip() for m in args.models.split(",") if m.strip()],
            dpi=args.dpi,
        )
    )

    out_dir = Path("evals/results")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{store_name}_comparison.md"
    out_path.write_text(report, encoding="utf-8")
    print(f"\nReport written to: {out_path.resolve()}")


if __name__ == "__main__":
    main()
