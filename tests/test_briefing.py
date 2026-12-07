"""Zero-cost unit tests for Phase 3 proactive briefing, `/powiadomienia`, and `/koszty`."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest

from src.db.repositories.agent_run_repo import UserCostRow
from src.domain.schemas import MatchedDeal, ShoppingAdviceOutput
from src.interfaces.telegram.formatters import (
    format_family_costs,
    format_notifications_settings,
    format_proactive_briefing,
)
from src.interfaces.telegram.keyboards import NotificationPrefCallback, notifications_keyboard
from src.services.briefing_service import BriefingService


def test_format_family_costs_shows_pln_and_totals() -> None:
    empty = format_family_costs([], days=30)
    assert "Brak zarejestrowanych wywołań" in empty

    rows = [
        UserCostRow(
            label="Justyna",
            calls=12,
            tokens_in=10_000,
            tokens_out=2_000,
            cost_usd=Decimal("0.0500"),
        ),
        UserCostRow(
            label="Automat (gazetki)",
            calls=40,
            tokens_in=80_000,
            tokens_out=15_000,
            cost_usd=Decimal("0.2500"),
        ),
    ]
    html = format_family_costs(rows, days=30)
    assert "Justyna" in html
    assert "Automat (gazetki)" in html
    assert "~0.20 zł" in html
    assert "~1.00 zł" in html
    assert "~<b>1.20 zł</b>" in html
    assert "52 wywołań" in html
    assert "10k in / 2.0k out" in html
    assert "80k in / 15k out" in html
    assert "90k in / 17k out" in html


def test_notifications_formatter_and_keyboard() -> None:
    on_text = format_notifications_settings(enabled=True)
    off_text = format_notifications_settings(enabled=False)
    assert "Włączone" in on_text
    assert "Wyłączone" in off_text

    kb_on = notifications_keyboard(enabled=True)
    cb_on = NotificationPrefCallback.unpack(kb_on.inline_keyboard[0][0].callback_data or "")
    assert cb_on.action == "disable"

    kb_off = notifications_keyboard(enabled=False)
    cb_off = NotificationPrefCallback.unpack(kb_off.inline_keyboard[0][0].callback_data or "")
    assert cb_off.action == "enable"


def test_format_proactive_briefing_contains_items_and_deals() -> None:
    advice = ShoppingAdviceOutput(
        summary_text="Najtaniej masło i mleko kupisz dziś w Biedronce.",
        recommended_stores=["biedronka"],
        matched_deals=[
            MatchedDeal(
                store_name="biedronka",
                product_name="Masło Ekstra 200 g",
                promo_price=Decimal("4.99"),
                unit_price_text="24.95 zł/kg",
                valid_to=date(2026, 12, 6),
            )
        ],
    )
    html = format_proactive_briefing(advice, ["masło", "mleko"], today=date(2026, 12, 3))
    assert "Twój briefing zakupowy" in html
    assert "masło, mleko" in html
    assert "4.99 zł" in html
    assert "/powiadomienia" in html


class _FakeSession:
    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None


@pytest.mark.asyncio
async def test_briefing_service_respects_opt_in_signals_and_deals() -> None:
    u_off = SimpleNamespace(
        id=uuid.uuid4(),
        telegram_id=101,
        display_name="Wyłączony",
        notification_prefs={"proactive_briefing": False},
    )
    u_empty = SimpleNamespace(
        id=uuid.uuid4(),
        telegram_id=102,
        display_name="Brak sygnałów",
        notification_prefs={"proactive_briefing": True},
    )
    u_hit = SimpleNamespace(
        id=uuid.uuid4(),
        telegram_id=103,
        display_name="Aktywny",
        notification_prefs={"proactive_briefing": True},
    )

    sent_payloads: list[dict[str, object]] = []

    def _tg_handler(request: httpx.Request) -> httpx.Response:
        sent_payloads.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"ok": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_tg_handler)) as client:
        service = BriefingService(_FakeSession(), http_client=client)  # type: ignore[arg-type]

        async def _list_users() -> list[object]:
            return [u_off, u_empty, u_hit]

        async def _get_latest_pantry(uid: uuid.UUID) -> object | None:
            if uid == u_hit.id:
                return SimpleNamespace(
                    captured_at=datetime.now(UTC),
                    detected_items=[
                        {"name": "mleko", "level": "low"},
                        {"name": "jajka", "level": "high"},
                    ],
                )
            return None

        async def _get_records(_uid: uuid.UUID) -> list[object]:
            return []

        async def _fake_advice(_uid: uuid.UUID, _q: str, **_kw: object) -> ShoppingAdviceOutput:
            return ShoppingAdviceOutput(
                summary_text="Mleko jest w promocji w Lidlu.",
                recommended_stores=["lidl"],
                matched_deals=[
                    MatchedDeal(
                        store_name="lidl",
                        product_name="Mleko Pilos 3,2% 1 L",
                        promo_price=Decimal("2.99"),
                    )
                ],
            )

        service._users.list_active_users = _list_users  # type: ignore[method-assign]
        service._pantry.get_latest = _get_latest_pantry  # type: ignore[method-assign]
        service._receipts.list_confirmed_purchase_records = _get_records  # type: ignore[method-assign]
        service._advisor.get_advice = _fake_advice  # type: ignore[method-assign]

        # 1. Dry-run sends zero Telegram messages
        dry_report = await service.run_for_all_users(
            dry_run=True, bot_token="TOK", today=date(2026, 12, 3)
        )
        assert dry_report.total_would_send == 1
        assert len(sent_payloads) == 0

        # 2. Live run sends ONLY to u_hit
        live_report = await service.run_for_all_users(
            dry_run=False, bot_token="TOK", today=date(2026, 12, 3)
        )
        statuses = {r.telegram_id: r.status for r in live_report.results}
        assert statuses == {
            101: "skipped_disabled",
            102: "skipped_no_signals",
            103: "sent",
        }
        assert len(sent_payloads) == 1
        assert sent_payloads[0]["chat_id"] == 103
        assert "mleko" in str(sent_payloads[0]["text"]).lower()


@pytest.mark.asyncio
async def test_briefing_service_skips_telegram_when_advisor_finds_no_deals() -> None:
    u_hit = SimpleNamespace(
        id=uuid.uuid4(),
        telegram_id=201,
        display_name="Brak okazji",
        notification_prefs={"proactive_briefing": True},
    )
    called_tg = False

    def _tg_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal called_tg
        called_tg = True
        return httpx.Response(200, json={"ok": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_tg_handler)) as client:
        service = BriefingService(_FakeSession(), http_client=client)  # type: ignore[arg-type]

        async def _list_users() -> list[object]:
            return [u_hit]

        async def _get_latest_pantry(_uid: uuid.UUID) -> object:
            return SimpleNamespace(
                captured_at=datetime.now(UTC),
                detected_items=[{"name": "kawa", "level": "empty"}],
            )

        async def _get_records(_uid: uuid.UUID) -> list[object]:
            return []

        async def _empty_advice(_uid: uuid.UUID, _q: str, **_kw: object) -> ShoppingAdviceOutput:
            return ShoppingAdviceOutput(
                summary_text="Brak promocji na kawę w tym tygodniu.",
                recommended_stores=[],
                matched_deals=[],
            )

        service._users.list_active_users = _list_users  # type: ignore[method-assign]
        service._pantry.get_latest = _get_latest_pantry  # type: ignore[method-assign]
        service._receipts.list_confirmed_purchase_records = _get_records  # type: ignore[method-assign]
        service._advisor.get_advice = _empty_advice  # type: ignore[method-assign]

        report = await service.run_for_all_users(
            dry_run=False, bot_token="TOK", today=date(2026, 12, 3)
        )
        assert report.total_sent == 0
        assert report.results[0].status == "skipped_no_deals"
        assert called_tg is False
