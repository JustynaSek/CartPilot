"""Zero-cost unit tests for staple products, email providers (SMTP/Resend), and email digests."""

from __future__ import annotations

import json
import uuid
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from pydantic import SecretStr

from src.agents.advisor import format_preloaded_profile_context
from src.core.config import Settings
from src.domain.schemas import MatchedDeal, ShoppingAdviceOutput, UserProfileOutput
from src.interfaces.telegram.formatters import (
    format_email_settings,
    format_notifications_settings,
    format_profile,
    format_shopping_advice_compact,
    format_staples_list,
)
from src.interfaces.telegram.keyboards import EmailDigestPrefCallback, notifications_keyboard
from src.providers.email import (
    OutgoingEmail,
    ResendEmailProvider,
    SmtpEmailProvider,
    create_email_provider,
)
from src.services.email_digest_service import (
    EmailDigestService,
    render_new_flyers_email,
)
from src.services.profile_service import parse_staple_products, validate_email_address


def test_parse_staple_products_and_validate_email() -> None:
    items = parse_staple_products("Masło, mleko bez laktozy; masło\n  kawa   ziarnista , ")
    assert items == ["Masło", "mleko bez laktozy", "kawa ziarnista"]

    assert validate_email_address("  Justyna.Test@Gmail.COM ") == "justyna.test@gmail.com"
    with pytest.raises(ValueError):
        validate_email_address("not-an-email")
    with pytest.raises(ValueError):
        validate_email_address("bad@domain")


def test_email_provider_factory_and_github_empty_env_coercion() -> None:
    # GitHub Actions passes empty strings for unset secrets/vars — Settings must not crash.
    empty_settings = Settings(
        email_provider="",  # type: ignore[arg-type]
        email_from="",
        smtp_host="",
        smtp_port="",  # type: ignore[arg-type]
        smtp_user="",
        smtp_password="",  # type: ignore[arg-type]
        resend_api_key="",  # type: ignore[arg-type]
    )
    assert empty_settings.email_provider == "auto"
    assert empty_settings.smtp_host == "smtp.gmail.com"
    assert empty_settings.smtp_port == 587
    assert create_email_provider(empty_settings) is None

    smtp_settings = Settings(
        email_provider="auto",
        smtp_user="sender@example.test",
        smtp_password=SecretStr("dummy-smtp-credential"),
    )
    assert isinstance(create_email_provider(smtp_settings), SmtpEmailProvider)

    resend_settings = Settings(
        email_provider="auto",
        resend_api_key=SecretStr("dummy-resend-token"),
    )
    assert isinstance(create_email_provider(resend_settings), ResendEmailProvider)

    forced_resend = Settings(
        email_provider="resend",
        smtp_user="sender@example.test",
        smtp_password=SecretStr("dummy-smtp-credential"),
        resend_api_key=SecretStr("dummy-resend-token"),
    )
    assert isinstance(create_email_provider(forced_resend), ResendEmailProvider)


@pytest.mark.asyncio
async def test_resend_provider_sends_expected_http_payload() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json={"id": "em_123"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = ResendEmailProvider(
            api_key="dummy-resend-token",
            from_address="CartPilot <hello@example.test>",
            http_client=client,
        )
        await provider.send(
            OutgoingEmail(
                to="user@example.com",
                subject="Nowe gazetki",
                html_body="<p>Cześć!</p>",
                text_body="Cześć!",
            )
        )

    assert len(captured) == 1
    req = captured[0]
    assert req.headers["authorization"] == "Bearer dummy-resend-token"
    body = json.loads(req.content)
    assert body["from"] == "CartPilot <hello@example.test>"
    assert body["to"] == ["user@example.com"]
    assert body["subject"] == "Nowe gazetki"
    assert body["html"] == "<p>Cześć!</p>"


def test_smtp_provider_builds_utf8_multipart_mime() -> None:
    provider = SmtpEmailProvider(
        host="smtp.example.test",
        port=587,
        username="sender@example.test",
        password="dummy-smtp-credential",
        from_address="CartPilot <sender@example.test>",
    )
    mime = provider._build_mime(
        OutgoingEmail(
            to="recipient@example.test",
            subject="🛒 Nowe gazetki: Lidl",
            html_body="<h1>Masło 4,99 zł</h1>",
            text_body="Masło 4,99 zł",
        )
    )
    assert mime["From"] == "CartPilot <sender@example.test>"
    assert mime["To"] == "recipient@example.test"
    assert "Lidl" in str(mime["Subject"])
    assert mime.is_multipart()


def test_render_new_flyers_email_and_profile_formatters() -> None:
    advice = ShoppingAdviceOutput(
        summary_text="Najlepiej pojechać dziś do **Lidla** po masło i kawę.",
        highlights=[
            "**Lidl** — masło za **24,95 zł/kg**",
            "**Brak promocji:** <script>x</script> jogurt",
        ],
        recommended_stores=["lidl", "stokrotka"],
        matched_deals=[
            MatchedDeal(
                store_name="lidl",
                product_name="Masło Ekstra Pilos 200 g",
                promo_price=Decimal("4.99"),
                unit_price_text="24,95 zł/kg",
                conditions="przy zakupie 3 szt. z Lidl Plus",
                valid_from=date(2026, 12, 7),
                valid_to=date(2026, 12, 9),
                comparison_note="🔥 Dobra okazja (zwykle ~7,49 zł)",
            ),
            MatchedDeal(
                store_name="stokrotka",
                store_format="express",
                product_name="Kawa ziarnista Lavazza 1 kg",
                promo_price=Decimal("59.99"),
                valid_from=date(2026, 12, 9),
                valid_to=date(2026, 12, 13),
            ),
        ],
        avoided_store_note="Pominęłam Biedronkę zgodnie z Twoim profilem.",
    )
    email = render_new_flyers_email(
        recipient_email="justyna@example.com",
        display_name="Justyna",
        advice=advice,
        new_stores=["lidl", "stokrotka"],
        staple_products=["masło", "kawa ziarnista"],
        shopping_list=["kapsułki do zmywarki", "oliwa"],
        today=date(2026, 12, 7),
    )
    assert "Lidl, Stokrotka" in email.subject
    assert "STOKROTKA EXPRESS" in email.html_body
    assert "WKRÓTCE" in email.html_body
    assert "4,99 zł" in email.html_body
    assert "kapsułki do zmywarki, oliwa" in email.html_body
    assert "kapsułki do zmywarki, oliwa" in email.text_body
    assert "masło, kawa ziarnista" in email.html_body
    assert "<strong>Lidla</strong>" in email.html_body
    assert "<strong>24,95 zł/kg</strong>" in email.html_body
    assert "<script>" not in email.html_body
    assert "Pominęłam Biedronkę" in email.text_body

    tg_compact = format_shopping_advice_compact(advice)
    assert "<b>Lidla</b>" in tg_compact
    assert "<b>24,95 zł/kg</b>" in tg_compact
    assert "<script>" not in tg_compact

    generic_email = render_new_flyers_email(
        recipient_email="justyna@example.com",
        display_name="Justyna",
        advice=advice,
        new_stores=[],
        today=date(2026, 12, 7),
    )
    assert "Nowe gazetki promocyjne" in generic_email.subject
    assert "Nowe gazetki: nowe gazetki" not in generic_email.html_body

    profile = UserProfileOutput(
        profile_markdown="Kupuje głównie w Lidlu.",
        preferred_stores=["lidl"],
        avoided_stores=["biedronka"],
        staple_products=["masło", "mleko bez laktozy"],
        custom_rules=[],
    )
    prompt_ctx = format_preloaded_profile_context(profile)
    assert "masło, mleko bez laktozy" in prompt_ctx
    assert "masło, mleko bez laktozy" in format_profile(profile)
    assert "masło" in format_staples_list(["masło"], saved=True)
    assert "brak" in format_email_settings(None, enabled=False).lower() or "nie masz" in (
        format_email_settings(None, enabled=False).lower()
    )

    notif_html = format_notifications_settings(
        enabled=False,
        email="justyna@example.com",
        email_digest_enabled=True,
    )
    assert "justyna@example.com" in notif_html
    kb = notifications_keyboard(enabled=False, email_digest_enabled=True)
    assert len(kb.inline_keyboard) == 2
    cb = EmailDigestPrefCallback.unpack(kb.inline_keyboard[1][0].callback_data or "")
    assert cb.action == "disable"


class _FakeEmailProvider:
    def __init__(self) -> None:
        self.sent: list[OutgoingEmail] = []

    async def send(self, message: OutgoingEmail) -> None:
        self.sent.append(message)


class _DummySession:
    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None


@pytest.mark.asyncio
async def test_email_digest_service_filters_and_sends_only_when_deals_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    u_disabled = SimpleNamespace(
        id=uuid.uuid4(),
        telegram_id=1,
        display_name="Wyłączony",
        email="off@example.com",
        notification_prefs={"email_digest": False},
    )
    u_no_email = SimpleNamespace(
        id=uuid.uuid4(),
        telegram_id=2,
        display_name="BezMaila",
        email=None,
        notification_prefs={"email_digest": True},
    )
    u_active = SimpleNamespace(
        id=uuid.uuid4(),
        telegram_id=3,
        display_name="Justyna",
        email="justyna@example.com",
        notification_prefs={"email_digest": True},
    )
    u_no_deals = SimpleNamespace(
        id=uuid.uuid4(),
        telegram_id=4,
        display_name="Mąż",
        email="maz@example.com",
        notification_prefs={"email_digest": True},
    )

    fake_provider = _FakeEmailProvider()
    service = EmailDigestService(
        _DummySession(),  # type: ignore[arg-type]
        email_provider=fake_provider,
    )

    async def fake_list_active() -> list[object]:
        return [u_disabled, u_no_email, u_active, u_no_deals]

    async def fake_get_profile(user_id: uuid.UUID) -> object:
        return SimpleNamespace(staple_products=["masło", "kawa"])

    async def fake_restock(user_id: uuid.UUID, *, today: date | None = None) -> list[str]:
        return ["mleko"] if user_id == u_active.id else []

    async def fake_get_advice(
        user_id: uuid.UUID,
        question: str,
        *,
        today: date | None = None,
        trigger_type: str = "email_digest",
    ) -> ShoppingAdviceOutput:
        assert trigger_type == "email_digest"
        if user_id == u_no_deals.id:
            return ShoppingAdviceOutput(summary_text="Brak promocji.", matched_deals=[])
        return ShoppingAdviceOutput(
            summary_text="Masło w Lidlu za 4,99 zł!",
            recommended_stores=["lidl"],
            matched_deals=[
                MatchedDeal(
                    store_name="lidl",
                    product_name="Masło Ekstra 200 g",
                    promo_price=Decimal("4.99"),
                )
            ],
        )

    monkeypatch.setattr(service._users, "list_active_users", fake_list_active)
    monkeypatch.setattr(service._profiles, "get_or_create", fake_get_profile)
    monkeypatch.setattr(service._briefing, "collect_restock_signals", fake_restock)
    monkeypatch.setattr(service._advisor, "get_advice", fake_get_advice)

    # 1. Dry run must not send emails
    dry_report = await service.send_new_flyers_digest(
        new_stores=["lidl", "biedronka"],
        dry_run=True,
        today=date(2026, 12, 7),
    )
    assert dry_report.total_sent == 0
    assert dry_report.total_would_send == 2
    assert len(fake_provider.sent) == 0

    # 2. Live run sends ONLY to u_active (u_no_deals skipped due to empty deals)
    live_report = await service.send_new_flyers_digest(
        new_stores=["lidl", "biedronka"],
        dry_run=False,
        today=date(2026, 12, 7),
    )
    statuses = {r.display_name: r.status for r in live_report.results}
    assert statuses == {
        "Wyłączony": "skipped_disabled",
        "BezMaila": "skipped_no_email",
        "Justyna": "sent",
        "Mąż": "skipped_no_deals",
    }
    assert live_report.total_sent == 1
    assert len(fake_provider.sent) == 1
    assert fake_provider.sent[0].to == "justyna@example.com"
