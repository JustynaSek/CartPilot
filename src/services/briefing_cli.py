"""CLI for sending proactive shopping briefings to opted-in CartPilot users.

Examples:
    # Zero-cost preview (checks who opted in and what items are running low):
    uv run python -m src.services.briefing_cli --dry-run

    # Live run (used by GitHub Actions Friday morning cron):
    uv run python -m src.services.briefing_cli
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os

from src.core.config import get_settings
from src.core.database import SessionFactory, dispose_engine
from src.services.briefing_service import BriefingService


async def _run(args: argparse.Namespace) -> None:
    settings = get_settings()
    if settings.gemini_api_key is not None and "GEMINI_API_KEY" not in os.environ:
        os.environ["GEMINI_API_KEY"] = settings.gemini_api_key.get_secret_value()

    try:
        async with SessionFactory() as session:
            service = BriefingService(session, settings=settings, reasoning_model=args.model)
            report = await service.run_for_all_users(dry_run=args.dry_run)
    finally:
        await dispose_engine()

    print(f"\n=== Proactive Briefing Report (dry_run={report.dry_run}) ===")
    for item in report.results:
        items_str = ", ".join(item.restock_items[:6]) if item.restock_items else "-"
        extra = ""
        if item.deals_count:
            extra += f" | deals={item.deals_count}"
        if item.error_message:
            extra += f" | error={item.error_message}"
        print(
            f"  [{item.status:20}] {item.display_name} ({item.telegram_id}) "
            f"| items=[{items_str}]{extra}"
        )

    if report.dry_run:
        print(f"\nSummary: {report.total_would_send} user(s) ready for briefing.")
    else:
        print(f"\nSummary: {report.total_sent} briefing(s) sent.")


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    parser = argparse.ArgumentParser(
        description="Send proactive shopping briefings to opted-in Telegram users."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Check opted-in users and restock signals without calling LLM or Telegram.",
    )
    parser.add_argument("--model", default=None, help="Optional reasoning model override")
    args = parser.parse_args()
    asyncio.run(_run(args))


if __name__ == "__main__":
    main()
