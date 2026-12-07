"""CLI for sending or previewing personalized post-flyer email digests.

Examples:
    # Zero-cost dry run (lists opted-in recipients without calling Gemini or sending mail):
    uv run python -m src.services.email_digest_cli --dry-run

    # Send a real test digest to one user:
    uv run python -m src.services.email_digest_cli --stores lidl,biedronka --telegram-id 123456
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os

from src.core.config import get_settings
from src.core.database import SessionFactory, dispose_engine
from src.services.email_digest_service import EmailDigestService


async def _run(args: argparse.Namespace) -> None:
    settings = get_settings()
    if settings.gemini_api_key is not None and "GEMINI_API_KEY" not in os.environ:
        os.environ["GEMINI_API_KEY"] = settings.gemini_api_key.get_secret_value()

    stores = [s.strip() for s in args.stores.split(",") if s.strip()] if args.stores else []

    try:
        async with SessionFactory() as session:
            service = EmailDigestService(session, settings=settings)
            report = await service.send_new_flyers_digest(
                new_stores=stores,
                dry_run=args.dry_run,
                only_telegram_id=args.telegram_id,
            )
    finally:
        await dispose_engine()

    print(
        f"\n=== Email Digest Report (dry_run={report.dry_run}, "
        f"stores={','.join(report.new_stores) or 'all'}) ==="
    )
    for item in report.results:
        extra = f" | deals={item.deals_count}" if item.deals_count else ""
        if item.error_message:
            extra += f" | error={item.error_message}"
        print(
            f"  [{item.status:20}] {item.display_name} "
            f"({item.email or 'brak e-maila'}){extra}"
        )
    print(f"\nTotals: sent={report.total_sent}, would_send={report.total_would_send}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Send CartPilot post-flyer email digests.")
    parser.add_argument(
        "--stores",
        default="",
        help="Comma-separated newly synced store names (optional).",
    )
    parser.add_argument(
        "--telegram-id",
        type=int,
        default=None,
        help="Optional Telegram ID to target a single user (great for testing).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="List opted-in email recipients without calling Gemini or sending mail.",
    )
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args()

    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    asyncio.run(_run(args))


if __name__ == "__main__":
    main()
