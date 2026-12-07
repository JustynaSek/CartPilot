"""CLI for automated HTTP flyer discovery and ingestion across Polish supermarket chains.

Examples:
    # Zero-cost preview (discovers flyers and checks DB deduplication without calling Gemini):
    uv run python -m src.services.flyer_sync_cli --dry-run

    # Ingest new flyers for selected stores:
    uv run python -m src.services.flyer_sync_cli --stores lidl,kaufland,dino --max-pages 20
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os

from src.core.config import get_settings
from src.core.database import SessionFactory, dispose_engine
from src.providers.fetchers import FETCHERS
from src.services.email_digest_service import EmailDigestService
from src.services.flyer_alerts import build_freshness_alert_html, send_telegram_alert
from src.services.flyer_service import FlyerService
from src.services.flyer_sync_service import FlyerSyncService
from src.services.retention_service import RetentionService


async def _run(args: argparse.Namespace) -> None:
    settings = get_settings()
    if settings.gemini_api_key is not None and "GEMINI_API_KEY" not in os.environ:
        os.environ["GEMINI_API_KEY"] = settings.gemini_api_key.get_secret_value()

    store_names = (
        [s.strip() for s in args.stores.split(",") if s.strip()] if args.stores else None
    )

    try:
        if args.dry_run and args.no_db:
            service = FlyerSyncService(None, settings=settings, flyer_model=args.model)
            report = await service.sync_stores(
                store_names=store_names,
                dry_run=True,
                include_non_grocery=args.include_non_grocery,
                max_pages=args.max_pages,
                max_total_pages=args.max_total_pages,
                max_flyers_per_store=args.max_flyers_per_store,
                dpi=args.dpi,
                max_concurrency=args.concurrency,
            )
        else:
            async with SessionFactory() as session:
                service = FlyerSyncService(session, settings=settings, flyer_model=args.model)
                report = await service.sync_stores(
                    store_names=store_names,
                    dry_run=args.dry_run,
                    include_non_grocery=args.include_non_grocery,
                    max_pages=args.max_pages,
                    max_total_pages=args.max_total_pages,
                    max_flyers_per_store=args.max_flyers_per_store,
                    dpi=args.dpi,
                    max_concurrency=args.concurrency,
                )
                if not args.dry_run:
                    retention = await RetentionService(session).purge_stale_data()
                    await session.commit()
                    print(
                        "\nRetention cleanup: "
                        f"offers={retention.expired_offers_deleted}, "
                        f"pantry={retention.old_pantry_deleted}, "
                        f"stale_pending={retention.stale_pending_receipts_deleted}, "
                        f"old_receipts={retention.old_receipts_deleted}, "
                        f"agent_runs={retention.old_agent_runs_deleted}"
                    )
                if args.notify_owner and not args.dry_run:
                    freshness = await FlyerService(session, settings=settings).get_store_freshness(
                        monitored_stores=store_names or sorted(FETCHERS)
                    )
                    item_errors = [
                        f"{i.store_name}/{i.title}: {i.error_message}"
                        for i in report.items
                        if i.status == "error" and i.error_message
                    ]
                    alert_html = build_freshness_alert_html(
                        freshness,
                        store_errors=report.store_errors,
                        item_errors=item_errors,
                    )
                    owner_id = settings.effective_owner_telegram_id
                    if alert_html and owner_id and settings.telegram_bot_token:
                        sent = await send_telegram_alert(
                            bot_token=settings.telegram_bot_token.get_secret_value(),
                            chat_id=owner_id,
                            text=alert_html,
                        )
                        print(f"\nOwner freshness alert sent={sent} (chat_id={owner_id})")
                    elif alert_html:
                        print(
                            "\nStale/error alert detected, but OWNER_TELEGRAM_ID or "
                            "TELEGRAM_BOT_TOKEN is not configured — skipping Telegram alert."
                        )
                if args.send_email_digest and not args.dry_run:
                    new_stores = sorted(
                        {item.store_name for item in report.items if item.status == "ingested"}
                    )
                    if new_stores:
                        digest_report = await EmailDigestService(
                            session, settings=settings
                        ).send_new_flyers_digest(new_stores=new_stores)
                        print(
                            "\nPost-flyer email digest: "
                            f"new_stores={','.join(new_stores)}, "
                            f"sent={digest_report.total_sent}, "
                            f"evaluated={len(digest_report.results)}"
                        )
                        for res in digest_report.results:
                            err = f" ({res.error_message})" if res.error_message else ""
                            print(f"  [{res.status:20}] {res.display_name}{err}")
                    else:
                        print("\nPost-flyer email digest skipped: no new flyers ingested.")
    finally:
        if not (args.dry_run and args.no_db):
            await dispose_engine()

    print(f"\n=== Flyer Sync Report (dry_run={report.dry_run}) ===")
    for item in report.items:
        dates = (
            f"{item.valid_from}..{item.valid_to}"
            if item.valid_from or item.valid_to
            else "dates: from cover"
        )
        extra = ""
        if item.status == "ingested":
            extra = f" | pages={item.pages_processed}, offers={item.offers_saved}"
        elif item.kind == "images" and item.pages_processed:
            extra = f" | img_pages={item.pages_processed}"
        elif item.error_message:
            extra = f" | error={item.error_message}"
        print(
            f"  [{item.status:24}] {item.store_name:18} ({item.kind:6}) "
            f"{item.title} [{dates}]{extra}"
        )

    if report.store_errors:
        print("\nStore discovery errors:")
        for store, err in report.store_errors.items():
            print(f"  ! {store}: {err}")

    if report.dry_run:
        print(f"\nSummary: {report.total_would_ingest} flyer(s) ready to ingest.")
    else:
        print(
            f"\nSummary: {report.total_ingested} flyer(s) ingested, "
            f"{report.total_offers_saved} offer(s) saved."
        )


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    available = ", ".join(sorted(FETCHERS))
    parser = argparse.ArgumentParser(
        description=f"Automatically discover & ingest supermarket flyers. Stores: {available}"
    )
    parser.add_argument(
        "--stores",
        default=None,
        help=f"Comma-separated store list (default: all -> {available})",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Discover flyers and check deduplication without downloading PDFs or calling Gemini.",
    )
    parser.add_argument(
        "--no-db",
        action="store_true",
        help="With --dry-run, skip DB deduplication lookup (useful offline / without DB).",
    )
    parser.add_argument(
        "--include-non-grocery",
        action="store_true",
        help="Also process non-grocery thematic catalogs (toys, wine, home, etc.).",
    )
    parser.add_argument("--max-pages", type=int, default=None, help="Cap pages per flyer")
    parser.add_argument(
        "--max-total-pages",
        type=int,
        default=None,
        help="Hard cap on total Vision pages across the entire sync run (cost guard)",
    )
    parser.add_argument(
        "--max-flyers-per-store",
        type=int,
        default=None,
        help="Cap number of new flyers processed per store",
    )
    parser.add_argument("--dpi", type=int, default=150, help="PDF render DPI (default: 150)")
    parser.add_argument("--concurrency", type=int, default=3, help="Max concurrent Vision calls")
    parser.add_argument("--model", default=None, help="Optional model override")
    parser.add_argument(
        "--notify-owner",
        action="store_true",
        help="Send a private Telegram alert to OWNER_TELEGRAM_ID if any store is stale or failed.",
    )
    parser.add_argument(
        "--send-email-digest",
        action="store_true",
        help="Send personalized HTML email digests to opted-in users when new flyers arrived.",
    )
    args = parser.parse_args()
    asyncio.run(_run(args))


if __name__ == "__main__":
    main()
