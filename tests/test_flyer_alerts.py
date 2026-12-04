"""Zero-cost unit tests for owner-only flyer freshness alerts and `/gazetki` formatter."""

from __future__ import annotations

import json
from datetime import date

import httpx
import pytest

from src.core.config import Settings
from src.db.repositories.offer_repo import StoreFreshness
from src.interfaces.telegram.formatters import format_store_freshness
from src.services.flyer_alerts import build_freshness_alert_html, send_telegram_alert


def test_effective_owner_telegram_id_prefers_explicit_owner_over_admins() -> None:
    s1 = Settings(_env_file=None, admin_telegram_ids=[111, 222], owner_telegram_id=999)
    assert s1.effective_owner_telegram_id == 999

    s2 = Settings(_env_file=None, admin_telegram_ids=[111, 222], owner_telegram_id=None)
    assert s2.effective_owner_telegram_id == 111

    s3 = Settings(_env_file=None, admin_telegram_ids=[], owner_telegram_id=None)
    assert s3.effective_owner_telegram_id is None

    # GitHub Actions passes unset secrets as empty strings (`OWNER_TELEGRAM_ID=""`).
    s4 = Settings(_env_file=None, admin_telegram_ids=[111], owner_telegram_id="")  # type: ignore[arg-type]
    assert s4.owner_telegram_id is None
    assert s4.effective_owner_telegram_id == 111


def test_build_freshness_alert_returns_none_when_all_fresh() -> None:
    rows = [
        StoreFreshness(store_name="biedronka", active_offers=45, latest_valid_to=date(2026, 12, 6)),
        StoreFreshness(store_name="lidl", active_offers=30, latest_valid_to=date(2026, 12, 5)),
    ]
    assert build_freshness_alert_html(rows) is None


def test_build_freshness_alert_lists_stale_stores_and_errors() -> None:
    rows = [
        StoreFreshness(store_name="biedronka", active_offers=45, latest_valid_to=date(2026, 12, 6)),
        StoreFreshness(store_name="aldi", active_offers=0, latest_valid_to=None),
    ]
    html = build_freshness_alert_html(
        rows,
        store_errors={"kaufland": "TimeoutError: read timeout"},
        item_errors=["dino/dino_49: 503 overloaded"],
    )
    assert html is not None
    assert "aldi" in html
    assert "0 aktywnych ofert" in html
    assert "kaufland" in html
    assert "dino/dino_49" in html
    assert "/gazetki" in html


@pytest.mark.asyncio
async def test_send_telegram_alert_posts_html_payload_and_handles_errors() -> None:
    captured: list[dict[str, object]] = []

    def _ok_handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://api.telegram.org/botTEST_TOKEN/sendMessage"
        captured.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"ok": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_ok_handler)) as client:
        ok = await send_telegram_alert(
            bot_token="TEST_TOKEN",
            chat_id=123456,
            text="<b>Alert</b>",
            client=client,
        )
    assert ok is True
    assert captured == [
        {
            "chat_id": 123456,
            "text": "<b>Alert</b>",
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
    ]

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _req: httpx.Response(500, text="boom"))
    ) as client:
        failed = await send_telegram_alert(
            bot_token="TEST_TOKEN",
            chat_id=123456,
            text="<b>Alert</b>",
            client=client,
        )
    assert failed is False


def test_format_store_freshness_renders_status_summary() -> None:
    rows = [
        StoreFreshness(store_name="biedronka", active_offers=88, latest_valid_to=date(2026, 12, 6)),
        StoreFreshness(store_name="delikatesy_centrum", active_offers=0, latest_valid_to=None),
    ]
    text = format_store_freshness(rows)
    assert "✅ <b>Biedronka</b> — 88 ofert (do 06.12.2026)" in text
    assert "⚠️ <b>Delikatesy Centrum</b> — brak aktywnych ofert" in text
    assert "Sklepy wymagające aktualizacji: <b>1</b>" in text
