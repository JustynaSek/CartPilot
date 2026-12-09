"""Zero-cost unit tests for CartPilot FastAPI REST API, Magic-Code Auth, and SPA fallback."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from pydantic import SecretStr

from src.core.config import Settings
from src.db.repositories.offer_repo import StoreFreshness
from src.domain.schemas import CadenceItem, MatchedDeal, PantryItem, ShoppingAdviceOutput
from src.interfaces.api.app import create_app
from src.interfaces.api.deps import (
    get_advisor_service,
    get_app_settings,
    get_briefing_service,
    get_db_session,
    get_email_provider,
    get_ingestion_service,
)
from src.providers.email import OutgoingEmail
from src.services.auth_service import (
    InvalidSessionTokenError,
    issue_session_token,
    verify_session_token,
)
from src.services.ingestion_service import IngestionOutcome


class _FakeEmailProvider:
    def __init__(self) -> None:
        self.sent: list[OutgoingEmail] = []

    async def send(self, message: OutgoingEmail) -> None:
        self.sent.append(message)


class _InMemoryState:
    """Tiny in-memory store backing repository monkeypatches for pure unit tests."""

    def __init__(self) -> None:
        self.users_by_email: dict[str, SimpleNamespace] = {}
        self.users_by_id: dict[uuid.UUID, SimpleNamespace] = {}
        self.profiles_by_uid: dict[uuid.UUID, SimpleNamespace] = {}
        self.codes: list[SimpleNamespace] = []

    def get_or_create_profile(self, user_id: uuid.UUID) -> SimpleNamespace:
        prof = self.profiles_by_uid.get(user_id)
        if prof is None:
            prof = SimpleNamespace(
                user_id=user_id,
                profile_markdown="",
                preferred_stores=[],
                avoided_stores=[],
                staple_products=[],
                shopping_list=[],
                custom_rules=[],
                receipts_since_last_update=0,
            )
            self.profiles_by_uid[user_id] = prof
        return prof


class _DummySession:
    def __init__(self) -> None:
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        return None


def test_session_token_roundtrip_tamper_and_expiry() -> None:
    uid = uuid.uuid4()
    now = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
    token, exp = issue_session_token(uid, secret="dummy-signing-key", ttl_days=30, now=now)
    assert exp == now + timedelta(days=30)
    assert verify_session_token(token, secret="dummy-signing-key", now=now) == uid

    with pytest.raises(InvalidSessionTokenError):
        verify_session_token(token + "x", secret="dummy-signing-key", now=now)

    with pytest.raises(InvalidSessionTokenError):
        verify_session_token(token, secret="other-signing-key", now=now)

    with pytest.raises(InvalidSessionTokenError):
        verify_session_token(
            token,
            secret="dummy-signing-key",
            now=now + timedelta(days=31),
        )


@pytest.mark.asyncio
async def test_api_magic_code_auth_profile_advice_and_flyers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _InMemoryState()
    fake_email = _FakeEmailProvider()
    dummy_session = _DummySession()

    settings = Settings(
        allowed_emails=["tester@example.test"],
        auth_secret_key=SecretStr("dummy-signing-key-for-tests"),
        cors_origins=["http://localhost:4200"],
    )

    # Patch repository methods so zero real DB connection is required.
    from src.db.repositories.auth_code_repo import AuthCodeRepository
    from src.db.repositories.profile_repo import ProfileRepository
    from src.db.repositories.user_repo import UserRepository
    from src.services.flyer_service import FlyerService

    async def _get_by_id(self: UserRepository, user_id: uuid.UUID) -> object | None:
        return state.users_by_id.get(user_id)

    async def _get_by_email(self: UserRepository, email: str) -> object | None:
        return state.users_by_email.get(email.strip().lower())

    async def _get_or_create_by_email(
        self: UserRepository,
        email: str,
        *,
        display_name: str | None = None,
        is_active: bool = True,
    ) -> tuple[object, bool]:
        norm = email.strip().lower()
        existing = state.users_by_email.get(norm)
        if existing is not None:
            return existing, False
        user = SimpleNamespace(
            id=uuid.uuid4(),
            telegram_id=None,
            email=norm,
            display_name=display_name or norm.split("@", 1)[0],
            is_active=is_active,
            notification_prefs={},
        )
        state.users_by_email[norm] = user
        state.users_by_id[user.id] = user
        return user, True

    async def _update_prefs(
        self: UserRepository,
        user_id: uuid.UUID,
        updates: dict[str, object],
    ) -> dict[str, object]:
        user = state.users_by_id[user_id]
        user.notification_prefs = {**user.notification_prefs, **updates}
        return user.notification_prefs

    async def _create_code(
        self: AuthCodeRepository,
        *,
        email: str,
        code_hash: str,
        expires_at: datetime,
    ) -> object:
        row = SimpleNamespace(
            id=uuid.uuid4(),
            email=email.strip().lower(),
            code_hash=code_hash,
            attempts=0,
            expires_at=expires_at,
            consumed_at=None,
            created_at=datetime.now(UTC),
        )
        state.codes.append(row)
        return row

    async def _get_latest_code(
        self: AuthCodeRepository,
        email: str,
        *,
        now: datetime | None = None,
    ) -> object | None:
        ref = now or datetime.now(UTC)
        matching = [
            c
            for c in state.codes
            if c.email == email.strip().lower() and c.consumed_at is None and c.expires_at > ref
        ]
        return matching[-1] if matching else None

    async def _inc_attempts(self: AuthCodeRepository, code: SimpleNamespace) -> int:
        code.attempts += 1
        return code.attempts

    async def _consume(
        self: AuthCodeRepository,
        code: SimpleNamespace,
        *,
        now: datetime | None = None,
    ) -> None:
        code.consumed_at = now or datetime.now(UTC)

    async def _get_or_create_profile(
        self: ProfileRepository,
        user_id: uuid.UUID,
    ) -> object:
        return state.get_or_create_profile(user_id)

    async def _set_display_name(
        self: UserRepository,
        user_id: uuid.UUID,
        display_name: str,
    ) -> object:
        cleaned = " ".join(display_name.strip().split())[:120]
        if not cleaned:
            raise ValueError("Imię nie może być puste.")
        user = state.users_by_id[user_id]
        user.display_name = cleaned
        return user

    async def _save_profile(
        self: ProfileRepository,
        user_id: uuid.UUID,
        output: object,
        *,
        reset_counter: bool = True,
    ) -> object:
        prof = state.get_or_create_profile(user_id)
        prof.profile_markdown = output.profile_markdown  # type: ignore[attr-defined]
        prof.preferred_stores = list(output.preferred_stores)  # type: ignore[attr-defined]
        prof.avoided_stores = list(output.avoided_stores)  # type: ignore[attr-defined]
        prof.staple_products = list(output.staple_products)  # type: ignore[attr-defined]
        prof.shopping_list = list(output.shopping_list)  # type: ignore[attr-defined]
        prof.custom_rules = list(output.custom_rules)  # type: ignore[attr-defined]
        return prof

    async def _set_shopping_list(
        self: ProfileRepository,
        user_id: uuid.UUID,
        items: list[str],
    ) -> object:
        prof = state.get_or_create_profile(user_id)
        prof.shopping_list = list(items)
        return prof

    async def _freshness(self: FlyerService) -> list[StoreFreshness]:
        return [
            StoreFreshness(
                store_name="lidl",
                active_offers=42,
                latest_valid_to=date(2026, 12, 13),
                is_stale=False,
            ),
            StoreFreshness(
                store_name="dino",
                active_offers=0,
                latest_valid_to=None,
                is_stale=True,
            ),
        ]

    monkeypatch.setattr(UserRepository, "get_by_id", _get_by_id)
    monkeypatch.setattr(UserRepository, "get_by_email", _get_by_email)
    monkeypatch.setattr(UserRepository, "get_or_create_by_email", _get_or_create_by_email)
    monkeypatch.setattr(UserRepository, "update_notification_prefs", _update_prefs)
    monkeypatch.setattr(UserRepository, "set_display_name", _set_display_name)
    monkeypatch.setattr(AuthCodeRepository, "create", _create_code)
    monkeypatch.setattr(AuthCodeRepository, "get_latest_active", _get_latest_code)
    monkeypatch.setattr(AuthCodeRepository, "increment_attempts", _inc_attempts)
    monkeypatch.setattr(AuthCodeRepository, "mark_consumed", _consume)
    monkeypatch.setattr(ProfileRepository, "get_or_create", _get_or_create_profile)
    monkeypatch.setattr(ProfileRepository, "save_profile", _save_profile)
    monkeypatch.setattr(ProfileRepository, "set_shopping_list", _set_shopping_list)
    monkeypatch.setattr(FlyerService, "get_store_freshness", _freshness)

    class _FakeBriefing:
        async def collect_restock_signals(self, user_id: uuid.UUID) -> list[str]:
            return ["mleko", "jajka"]

    pending_receipt_id = uuid.uuid4()

    class _FakeIngestion:
        def __init__(self) -> None:
            self.last_bytes: bytes = b""
            self.last_trigger: str = ""
            self.last_combined_count: int = 0

        async def process_photo(
            self,
            user: object,
            image_bytes: bytes,
            *,
            media_type: str = "image/jpeg",
            trigger_type: str = "web_photo",
        ) -> IngestionOutcome:
            self.last_bytes = image_bytes
            self.last_trigger = trigger_type
            return IngestionOutcome(
                status="receipt_pending_review",
                receipt_id=pending_receipt_id,
            )

        async def process_photos_combined(
            self,
            user: object,
            images: list[tuple[bytes, str]],
            *,
            trigger_type: str = "web_photo",
        ) -> IngestionOutcome:
            self.last_combined_count = len(images)
            self.last_trigger = trigger_type
            return IngestionOutcome(
                status="receipt_confirmed",
                receipt_id=pending_receipt_id,
            )

    from src.services.profile_service import (
        CadenceReport,
        CategoryStat,
        PantrySnapshotSummary,
        ProfileService,
        StatsReport,
        StoreStat,
    )

    async def _fake_set_receipt_status(
        self: ProfileService,
        user_id: uuid.UUID,
        receipt_id: uuid.UUID,
        new_status: str,
    ) -> bool:
        return receipt_id == pending_receipt_id

    async def _fake_auto_refresh(self: ProfileService, user_id: uuid.UUID) -> bool:
        return False

    async def _fake_cadence_report(
        self: ProfileService,
        user_id: uuid.UUID,
    ) -> CadenceReport:
        item = CadenceItem(
            normalized_name="masło ekstra",
            category="nabial",
            purchase_count=4,
            avg_interval_days=6.0,
            days_since_last=5.5,
            urgency_ratio=0.92,
            last_purchased_at=datetime(2026, 12, 4, 10, 0, tzinfo=UTC),
        )
        return CadenceReport(restock_candidates=[item], top_items=[item])

    async def _fake_stats(
        self: ProfileService,
        user_id: uuid.UUID,
        *,
        days: int = 30,
    ) -> StatsReport:
        return StatsReport(
            days=days,
            total_spend_pln=Decimal("420.50"),
            stores=[StoreStat(store="lidl", visits=4, total_pln=Decimal("320.50"))],
            categories=[CategoryStat(category="nabial", total_pln=Decimal("95.00"))],
            api_cost_usd=Decimal("0.1200"),
        )

    async def _fake_latest_pantry(
        self: ProfileService,
        user_id: uuid.UUID,
    ) -> PantrySnapshotSummary:
        return PantrySnapshotSummary(
            source_type="fridge",
            captured_at=datetime(2026, 12, 8, 9, 0, tzinfo=UTC),
            summary_note="Kończy się mleko i masło.",
            items=[PantryItem(name="mleko", category="nabial", level="low")],
        )

    monkeypatch.setattr(ProfileService, "set_receipt_status", _fake_set_receipt_status)
    monkeypatch.setattr(ProfileService, "maybe_auto_refresh_profile", _fake_auto_refresh)
    monkeypatch.setattr(ProfileService, "get_cadence_report", _fake_cadence_report)
    monkeypatch.setattr(ProfileService, "get_stats", _fake_stats)
    monkeypatch.setattr(ProfileService, "get_latest_pantry_snapshot", _fake_latest_pantry)

    class _FakeAdvisor:
        def __init__(self) -> None:
            self.last_question: str | None = None
            self.last_trigger: str | None = None

        async def get_advice(
            self,
            user_id: uuid.UUID,
            question: str,
            *,
            trigger_type: str = "web_chat",
        ) -> ShoppingAdviceOutput:
            self.last_question = question
            self.last_trigger = trigger_type
            return ShoppingAdviceOutput(
                summary_text="Najtaniej masło kupisz dziś w Lidlu.",
                recommended_stores=["lidl"],
                matched_deals=[
                    MatchedDeal(
                        store_name="lidl",
                        product_name="Masło Ekstra Pilos 200 g",
                        promo_price=Decimal("4.99"),
                        unit_price_text="24,95 zł/kg",
                    )
                ],
            )

    fake_advisor = _FakeAdvisor()
    fake_ingestion = _FakeIngestion()
    fake_briefing = _FakeBriefing()
    app = create_app(settings)
    app.dependency_overrides[get_app_settings] = lambda: settings
    app.dependency_overrides[get_email_provider] = lambda: fake_email
    app.dependency_overrides[get_advisor_service] = lambda: fake_advisor
    app.dependency_overrides[get_ingestion_service] = lambda: fake_ingestion
    app.dependency_overrides[get_briefing_service] = lambda: fake_briefing

    async def _override_db():
        yield dummy_session

    app.dependency_overrides[get_db_session] = _override_db

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        # 1. Health check
        health = await client.get("/health")
        assert health.status_code == 200
        assert health.json() == {"status": "ok"}

        # 2. Protected route without token -> 401
        unauth = await client.get("/api/me")
        assert unauth.status_code == 401

        # 3. Non-whitelisted email -> 403 (zero emails sent)
        blocked = await client.post(
            "/api/auth/request-code",
            json={"email": "stranger@example.test"},
        )
        assert blocked.status_code == 403
        assert len(fake_email.sent) == 0

        # 4. Whitelisted email -> sends 6-digit code
        req_resp = await client.post(
            "/api/auth/request-code",
            json={"email": "tester@example.test"},
        )
        assert req_resp.status_code == 200
        assert len(fake_email.sent) == 1
        match = re.search(r"\b(\d{6})\b", fake_email.sent[0].text_body)
        assert match is not None
        otp_code = match.group(1)

        # 5. Wrong code -> 401 and persists attempt increment
        wrong_code = "000000" if otp_code != "000000" else "999999"
        bad_verify = await client.post(
            "/api/auth/verify-code",
            json={"email": "tester@example.test", "code": wrong_code},
        )
        assert bad_verify.status_code == 401
        assert state.codes[-1].attempts == 1
        assert dummy_session.commits >= 1

        # 6. Correct code -> 200 + Bearer token
        ok_verify = await client.post(
            "/api/auth/verify-code",
            json={"email": "tester@example.test", "code": otp_code},
        )
        assert ok_verify.status_code == 200
        auth_data = ok_verify.json()
        token = auth_data["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        # Replay of the same one-time code must fail (401)
        replay = await client.post(
            "/api/auth/verify-code",
            json={"email": "tester@example.test", "code": otp_code},
        )
        assert replay.status_code == 401

        # 7. GET /api/me
        me = await client.get("/api/me", headers=headers)
        assert me.status_code == 200
        assert me.json()["email"] == "tester@example.test"
        assert me.json()["has_telegram"] is False

        # 8. PUT + GET /api/profile (including display_name)
        put_prof = await client.put(
            "/api/profile",
            headers=headers,
            json={
                "display_name": "Justyna",
                "preferred_stores": ["Lidl", "Kaufland"],
                "avoided_stores": ["Biedronka"],
                "staple_products": ["masło", "mleko bez laktozy", "masło"],
                "custom_rules": ["Format sklepu stokrotka: express"],
                "email_digest_enabled": True,
            },
        )
        assert put_prof.status_code == 200
        body = put_prof.json()
        assert body["display_name"] == "Justyna"
        assert body["preferred_stores"] == ["lidl", "kaufland"]
        assert body["avoided_stores"] == ["biedronka"]
        assert body["staple_products"] == ["masło", "mleko bez laktozy"]
        assert body["email_digest_enabled"] is True
        assert "lidl" in body["available_stores"]
        assert "stokrotka" in body["multi_format_stores"]

        # 8b. PUT + GET /api/shopping-list ("Co się kończy")
        put_list = await client.put(
            "/api/shopping-list",
            headers=headers,
            json={"items": ["kapsułki do zmywarki", "oliwa", "oliwa"]},
        )
        assert put_list.status_code == 200
        assert put_list.json()["items"] == ["kapsułki do zmywarki", "oliwa"]
        assert put_list.json()["suggested_from_history"] == ["mleko", "jajka"]

        get_list = await client.get("/api/shopping-list", headers=headers)
        assert get_list.status_code == 200
        assert get_list.json()["items"] == ["kapsułki do zmywarki", "oliwa"]

        # 8c. POST /api/photos (rejects non-image, accepts image bytes in RAM)
        bad_file = await client.post(
            "/api/photos",
            headers=headers,
            files={"file": ("notes.txt", b"hello", "text/plain")},
        )
        assert bad_file.status_code == 400

        ok_photo = await client.post(
            "/api/photos",
            headers=headers,
            files={"file": ("receipt.jpg", b"\xff\xd8\xff\xe0fakejpeg", "image/jpeg")},
        )
        assert ok_photo.status_code == 200
        assert ok_photo.json()["status"] == "receipt_pending_review"
        assert fake_ingestion.last_trigger == "web_photo"
        assert fake_ingestion.last_bytes.startswith(b"\xff\xd8")

        # 8c2. POST /api/photos/combined (multi-part long receipt / multi-shelf fridge)
        combined_ok = await client.post(
            "/api/photos/combined",
            headers=headers,
            files=[
                ("files", ("part1.jpg", b"\xff\xd8\xff\xe0part1", "image/jpeg")),
                ("files", ("part2.jpg", b"\xff\xd8\xff\xe0part2", "image/jpeg")),
            ],
        )
        assert combined_ok.status_code == 200
        assert combined_ok.json()["status"] == "receipt_confirmed"
        assert fake_ingestion.last_combined_count == 2

        too_many = await client.post(
            "/api/photos/combined",
            headers=headers,
            files=[
                ("files", (f"p{i}.jpg", b"\xff\xd8\xff\xe0x", "image/jpeg"))
                for i in range(6)
            ],
        )
        assert too_many.status_code == 400

        # 8d. POST /api/receipts/{id}/review
        confirm_resp = await client.post(
            f"/api/receipts/{pending_receipt_id}/review",
            headers=headers,
            json={"action": "confirm"},
        )
        assert confirm_resp.status_code == 200
        assert confirm_resp.json()["status"] == "confirmed"

        missing_resp = await client.post(
            f"/api/receipts/{uuid.uuid4()}/review",
            headers=headers,
            json={"action": "reject"},
        )
        assert missing_resp.status_code == 404

        # 9. POST /api/advice
        adv = await client.post(
            "/api/advice",
            headers=headers,
            json={"question": "Gdzie dziś kupię tanie masło?"},
        )
        assert adv.status_code == 200
        assert adv.json()["recommended_stores"] == ["lidl"]
        assert fake_advisor.last_trigger == "web_chat"

        # 10. GET /api/flyers/status
        flyers = await client.get("/api/flyers/status", headers=headers)
        assert flyers.status_code == 200
        assert flyers.json()["total_active_offers"] == 42
        assert flyers.json()["stale_count"] == 1

        # 11. GET /api/insights
        insights = await client.get("/api/insights?days=30", headers=headers)
        assert insights.status_code == 200
        ins = insights.json()
        assert ins["total_spend_pln"] == "420.50"
        assert ins["stores"][0]["label"] == "Lidl"
        assert ins["restock_candidates"][0]["normalized_name"] == "masło ekstra"
        assert ins["latest_pantry"]["items"][0]["name"] == "mleko"


@pytest.mark.asyncio
async def test_spa_static_fallback_serves_index_and_keeps_api_404(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html><body>Angular SPA</body></html>", encoding="utf-8")
    (tmp_path / "app.js").write_text("console.log('ok');", encoding="utf-8")

    settings = Settings(frontend_dist_dir=str(tmp_path))
    app = create_app(settings)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        root = await client.get("/")
        assert root.status_code == 200
        assert "Angular SPA" in root.text

        deep_route = await client.get("/profile")
        assert deep_route.status_code == 200
        assert "Angular SPA" in deep_route.text

        asset = await client.get("/app.js")
        assert asset.status_code == 200
        assert "console.log('ok');" in asset.text

        missing_api = await client.get("/api/does-not-exist")
        assert missing_api.status_code == 404


@pytest.mark.asyncio
async def test_production_runner_lifespan_starts_cleanly_without_telegram_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.interfaces.runner import build_production_app

    monkeypatch.setenv("RUN_TELEGRAM_BOT", "true")
    settings = Settings(telegram_bot_token=None)
    monkeypatch.setattr("src.interfaces.runner.get_settings", lambda: settings)

    app = build_production_app()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            resp = await client.get("/health")
            assert resp.status_code == 200
            assert resp.json() == {"status": "ok"}
