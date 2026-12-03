"""Owner-only Telegram alerts for stale supermarket flyers or sync failures."""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from html import escape

import httpx

from src.db.repositories.offer_repo import StoreFreshness

logger = logging.getLogger(__name__)


def build_freshness_alert_html(
    freshness: Sequence[StoreFreshness],
    *,
    store_errors: Mapping[str, str] | None = None,
    item_errors: Sequence[str] | None = None,
) -> str | None:
    """Build a concise Polish HTML alert ONLY when at least one store is stale or failed.

    Returns `None` when all monitored stores have active offers and zero errors (no spam).
    """
    stale = [row for row in freshness if row.is_stale]
    s_errors = dict(store_errors or {})
    i_errors = list(item_errors or [])

    if not stale and not s_errors and not i_errors:
        return None

    lines = ["⚠️ <b>CartPilot — uwaga na gazetki promocyjne</b>", ""]

    if stale:
        lines.append("<b>Sklepy bez aktualnych ofert:</b>")
        for row in stale:
            lines.append(f"• <b>{escape(row.store_name)}</b> — 0 aktywnych ofert")
        lines.append("")

    if s_errors:
        lines.append("<b>Błędy pobierania listy gazetek:</b>")
        for store, err in sorted(s_errors.items()):
            lines.append(f"• <b>{escape(store)}</b>: <code>{escape(err[:160])}</code>")
        lines.append("")

    if i_errors:
        lines.append("<b>Błędy przetwarzania gazetek:</b>")
        for err in i_errors[:5]:
            lines.append(f"• <code>{escape(err[:180])}</code>")
        lines.append("")

    lines.append("Sprawdź status w dowolnej chwili komendą /gazetki lub logi w GitHub Actions.")
    return "\n".join(lines).strip()


async def send_telegram_alert(
    *,
    bot_token: str,
    chat_id: int,
    text: str,
    client: httpx.AsyncClient | None = None,
) -> bool:
    """Send a single HTML alert message via Telegram Bot API."""
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    try:
        if client is not None:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
            return True
        async with httpx.AsyncClient(timeout=15.0) as local_client:
            resp = await local_client.post(url, json=payload)
            resp.raise_for_status()
            return True
    except Exception:
        logger.exception("Failed to send owner Telegram alert to chat_id=%s", chat_id)
        return False
