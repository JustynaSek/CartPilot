"""DB-backed tests for ProfileService (rolled-back PostgreSQL + FunctionModel, $0 API)."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from src.core.config import Settings, get_settings
from src.db.repositories import ReceiptRepository
from src.domain.receipt_math import validate_receipt
from src.domain.schemas import ReceiptExtraction, ReceiptItemExtraction
from src.services.profile_service import ProfileService


def _tool_reply(info: AgentInfo, payload: dict[str, object]) -> ModelResponse:
    return ModelResponse(parts=[ToolCallPart(tool_name=info.output_tools[0].name, args=payload)])


@pytest.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(get_settings().database_url)
    try:
        try:
            conn = await engine.connect()
        except (OSError, TimeoutError) as exc:
            pytest.skip(f"PostgreSQL not reachable: {exc.__class__.__name__}")

        trans = await conn.begin()
        session = AsyncSession(
            bind=conn,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            await session.close()
            await trans.rollback()
            await conn.close()
    finally:
        await engine.dispose()


async def test_register_telegram_user_auto_activates_admin(db_session: AsyncSession) -> None:
    settings = Settings(_env_file=None, admin_telegram_ids=[777_001])  # type: ignore[call-arg]
    service = ProfileService(db_session, settings=settings)

    admin, created_admin = await service.register_telegram_user(777_001, "Admin")
    assert created_admin is True
    assert admin.is_active is True

    guest, created_guest = await service.register_telegram_user(777_002, "Guest")
    assert created_guest is True
    assert guest.is_active is False


async def test_cadence_report_and_30_day_stats(db_session: AsyncSession) -> None:
    settings = Settings(_env_file=None, admin_telegram_ids=[777_010])  # type: ignore[call-arg]
    service = ProfileService(db_session, settings=settings)
    user, _ = await service.register_telegram_user(777_010, "Shopper")

    repo = ReceiptRepository(db_session)
    for day, status in [(10, "confirmed"), (15, "confirmed"), (16, "rejected")]:
        extraction = ReceiptExtraction(
            store_name="Lidl",
            store_normalized="lidl",
            purchased_at=datetime(2026, 11, day, 12, 0, tzinfo=UTC),
            total_amount=Decimal("20.00"),
            items=[
                ReceiptItemExtraction(
                    raw_name="MLEKO 2%",
                    normalized_name="mleko 2%",
                    category="nabial",
                    total_price=Decimal("20.00"),
                )
            ],
        )
        await repo.create_with_items(
            user_id=user.id,
            extraction=extraction,
            validation=validate_receipt(extraction),
            status=status,  # type: ignore[arg-type]
        )

    now = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
    cadence = await service.get_cadence_report(user.id, now=now)
    assert len(cadence.restock_candidates) == 1
    assert cadence.restock_candidates[0].normalized_name == "mleko 2%"
    assert cadence.restock_candidates[0].avg_interval_days == pytest.approx(5.0)

    stats = await service.get_stats(user.id, days=30, now=now)
    # Rejected receipt is excluded -> 2 * 20.00 = 40.00 PLN
    assert stats.total_spend_pln == Decimal("40.00")
    assert stats.stores[0].store == "lidl"
    assert stats.stores[0].visits == 2
    assert stats.categories[0].category == "nabial"


async def test_profile_chat_update_and_receipt_status(db_session: AsyncSession) -> None:
    fake_profiler = FunctionModel(
        lambda _m, info: _tool_reply(
            info,
            {
                "profile_markdown": "Kupuje głównie w Lidlu, omija Biedronkę.",
                "preferred_stores": ["lidl"],
                "avoided_stores": ["biedronka"],
                "custom_rules": ["bez słodyczy"],
            },
        )
    )
    settings = Settings(_env_file=None, admin_telegram_ids=[777_020])  # type: ignore[call-arg]
    service = ProfileService(db_session, settings=settings, reasoning_model=fake_profiler)
    user, _ = await service.register_telegram_user(777_020, "Shopper")

    updated = await service.update_profile_from_chat(user.id, "Unikam Biedronki, bez słodyczy.")
    assert updated.avoided_stores == ["biedronka"]

    persisted = await service.get_profile(user.id)
    assert persisted.preferred_stores == ["lidl"]
    assert persisted.custom_rules == ["bez słodyczy"]

    refreshed = await service.refresh_profile(user.id)
    assert refreshed.profile_markdown == "Kupuje głównie w Lidlu, omija Biedronkę."

    # Confirming a pending receipt updates its status
    extraction = ReceiptExtraction(
        store_name="Aldi",
        store_normalized="aldi",
        purchased_at=datetime(2026, 11, 20, 12, 0, tzinfo=UTC),
        total_amount=Decimal("10.00"),
        items=[
            ReceiptItemExtraction(
                raw_name="CHLEB",
                normalized_name="chleb",
                category="pieczywo",
                total_price=Decimal("10.00"),
            )
        ],
    )
    receipt = await ReceiptRepository(db_session).create_with_items(
        user_id=user.id,
        extraction=extraction,
        validation=validate_receipt(extraction),
        status="pending_review",
    )
    assert await service.set_receipt_status(user.id, receipt.id, "confirmed") is True
    assert receipt.status == "confirmed"
