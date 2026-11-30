"""CLI for ingesting local supermarket PDF flyers into PostgreSQL (`offers` table).

Example:
    uv run python -m src.services.flyer_cli --store lidl local_flyers/lidl.pdf --max-pages 10
"""

import argparse
import asyncio
import os
from pathlib import Path

from src.core.config import get_settings
from src.core.database import SessionFactory, dispose_engine
from src.services.flyer_service import FlyerService


def _parse_pages(spec: str | None) -> list[int] | None:
    if not spec:
        return None
    pages: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            start_s, end_s = part.split("-", maxsplit=1)
            pages.extend(range(int(start_s), int(end_s) + 1))
        else:
            pages.append(int(part))
    return pages


async def _run(args: argparse.Namespace, *, pdf_bytes: bytes, store_name: str) -> None:
    settings = get_settings()
    if settings.gemini_api_key is not None and "GEMINI_API_KEY" not in os.environ:
        os.environ["GEMINI_API_KEY"] = settings.gemini_api_key.get_secret_value()

    page_numbers = _parse_pages(args.pages)

    try:
        async with SessionFactory() as session:
            service = FlyerService(session, settings=settings, flyer_model=args.model)
            result = await service.ingest_pdf(
                pdf_bytes=pdf_bytes,
                store_name=store_name,
                dpi=args.dpi,
                max_pages=args.max_pages,
                page_numbers=page_numbers,
                max_concurrency=args.concurrency,
            )
            await session.commit()
            print(
                f"Done! store={result.store_name} | pages={result.pages_processed} "
                f"(non-grocery skipped: {result.pages_skipped_non_grocery}) | "
                f"offers_saved={result.offers_saved} | "
                f"valid={result.valid_from}..{result.valid_to}"
            )
    finally:
        await dispose_engine()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ingest a supermarket flyer PDF into CartPilot DB."
    )
    parser.add_argument("pdf_path", help="Path to local PDF file (e.g. local_flyers/lidl.pdf)")
    parser.add_argument("--store", help="Store name (e.g. lidl, biedronka, aldi)")
    parser.add_argument("--pages", help="1-based page list/ranges, e.g. '1,3-5'")
    parser.add_argument("--max-pages", type=int, default=None, help="Cap number of pages parsed")
    parser.add_argument("--dpi", type=int, default=150, help="Render DPI (default: 150)")
    parser.add_argument("--concurrency", type=int, default=3, help="Max concurrent Vision calls")
    parser.add_argument("--model", default=None, help="Optional model override (e.g. google:...)")
    args = parser.parse_args()

    pdf_path = Path(args.pdf_path)
    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF not found: {pdf_path}")

    asyncio.run(
        _run(
            args,
            pdf_bytes=pdf_path.read_bytes(),
            store_name=args.store or pdf_path.stem,
        )
    )


if __name__ == "__main__":
    main()
