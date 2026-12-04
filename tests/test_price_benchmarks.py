"""Unit & integration tests for `price_benchmarks`, immediate reject delete, and retention."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.agents.advisor import advisor_agent
from src.core.database import create_engine
from src.db.models import AgentRun, Offer, PantrySnapshot, PriceBenchmark, Receipt, User
from src.db.repositories.price_benchmark_repo import (
    PriceBenchmarkRepository,
    PriceObservation,
    _aggregate_batch,
)
from src.db.repositories.receipt_repo import ReceiptRepository
from src.domain.receipt_math import validate_receipt
from src.domain.schemas import ReceiptExtraction, ReceiptItemExtraction
from src.services.profile_service import ProfileService
from src.services.retention_service import RetentionService


# ---------------------------------------------------------------------------
# 1. Pure offline unit tests (0 DB, 0 LLM)
# ---------------------------------------------------------------------------
def test_aggregate_batch_merges_duplicate_keys_and_ignores_invalid() -> None:
    obs = [
        PriceObservation(
            normalized_name="Masło Ekstra",
            store_name="Biedronka",
            source_type="receipt",
            unit="szt",
            price=Decimal("6.49"),
            observed_at=date(2026, 11, 20),
        ),
        PriceObservation(
            normalized_name="  masło ekstra ",
            store_name="biedronka",
            source_type="receipt",
            unit="szt",
            price=Decimal("5.49"),
            observed_at=date(2026, 12, 1),
        ),
        PriceObservation(
            normalized_name="masło ekstra",
            store_name="biedronka",
            source_type="receipt",
            unit="szt",
            price=Decimal("0.00"),  # invalid, must be skipped
            observed_at=date(2026, 12, 2),
        ),
    ]
    rows = _aggregate_batch(obs)
    assert len(rows) == 1
    row = rows[0]
    assert row["normalized_name"] == "masło ekstra"
    assert row["min_price"] == Decimal("5.49")
    assert row["max_price"] == Decimal("6.49")
    assert row["price_sum"] == Decimal("11.98")
    assert row["sample_count"] == 2
    assert row["last_price"] == Decimal("5.49")
    assert row["last_seen_at"] == date(2026, 12, 1)


def test_advisor_registers_price_benchmark_tool_and_engine_recycles_pool() -> None:
    tool_names = set(advisor_agent._function_toolset.tools.keys())
    assert "get_price_benchmark" in tool_names

    eng = create_engine("postgresql+asyncpg://u:p@localhost:5432/db")
    assert eng.pool._recycle == 240  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# 2. PostgreSQL integration tests (rolled back cleanly; skipped if DB offline)
# ---------------------------------------------------------------------------
@pytest_asyncio.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    engine = create_engine()
    try:
        conn = await engine.connect()
    except (OSError, TimeoutError):
        await engine.dispose()
        pytest.skip("PostgreSQL not reachable (start Docker Compose to run integration tests)")

    trans = await conn.begin()
    factory = async_sessionmaker(bind=conn, expire_on_commit=False, autoflush=False)
    try:
        async with factory() as session:
            yield session
    finally:
        await trans.rollback()
        await conn.close()
        await engine.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_price_benchmark_incremental_rollup_and_search(db_session: AsyncSession) -> None:
    repo = PriceBenchmarkRepository(db_session)
    unique_item = f"imbir świeży {uuid.uuid4().hex[:6]}"

    await repo.record_observations(
        [
            PriceObservation(
                normalized_name=unique_item,
                store_name="biedronka",
                source_type="receipt",
                unit="kg",
                price=Decimal("24.00"),
                observed_at=date(2026, 11, 10),
            ),
            PriceObservation(
                normalized_name=unique_item,
                store_name="lidl",
                source_type="flyer",
                unit="kg",
                price=Decimal("19.99"),
                observed_at=date(2026, 11, 15),
            ),
        ]
    )
    # Second receipt observation updates min/max/avg/sample_count incrementally in O(1)
    await repo.record_observations(
        [
            PriceObservation(
                normalized_name=unique_item,
                store_name="biedronka",
                source_type="receipt",
                unit="kg",
                price=Decimal("20.00"),
                observed_at=date(2026, 12, 1),
            ),
        ]
    )

    hits = await repo.search_benchmarks(query_text=unique_item, query_embedding=None)
    assert len(hits) == 2
    by_source = {h.source_type: h for h in hits}
    assert by_source["receipt"].sample_count == 2
    assert by_source["receipt"].min_price == Decimal("20.00")
    assert by_source["receipt"].max_price == Decimal("24.00")
    assert by_source["receipt"].avg_price == Decimal("22.00")
    assert by_source["receipt"].last_price == Decimal("20.00")
    assert by_source["flyer"].min_price == Decimal("19.99")


@pytest.mark.integration
@pytest.mark.asyncio
async def test_reject_deletes_receipt_and_confirm_records_benchmark(
    db_session: AsyncSession,
) -> None:
    user = User(
        telegram_id=int(uuid.uuid4().int % 1_000_000_000),
        display_name="Test User",
        is_active=True,
    )
    db_session.add(user)
    await db_session.flush()

    unique_prod = f"płyn zimowy {uuid.uuid4().hex[:6]}"
    extraction = ReceiptExtraction(
        store_name="Biedronka",
        store_normalized="biedronka",
        purchased_at=datetime(2026, 12, 3, 10, 0, tzinfo=UTC),
        total_amount=Decimal("20.00"),
        items=[
            ReceiptItemExtraction(
                raw_name="PLYN ZIMOWY 5L",
                normalized_name=unique_prod,
                category="chemia_i_dom",
                quantity=Decimal("1"),
                unit="szt",
                unit_price=Decimal("19.99"),
                total_price=Decimal("19.99"),
            )
        ],
    )
    validation = validate_receipt(extraction)
    repo = ReceiptRepository(db_session)

    # 1. Rejected receipt is deleted immediately (not kept with status='rejected')
    r_reject = await repo.create_with_items(
        user_id=user.id,
        extraction=extraction,
        validation=validation,
        status="pending_review",
    )
    service = ProfileService(db_session)
    assert await service.set_receipt_status(user.id, r_reject.id, "rejected") is True
    assert await repo.get_by_id_for_user(r_reject.id, user.id) is None

    # 2. Confirmed receipt records anonymized benchmark
    r_confirm = await repo.create_with_items(
        user_id=user.id,
        extraction=extraction,
        validation=validation,
        status="pending_review",
    )
    assert await service.set_receipt_status(user.id, r_confirm.id, "confirmed") is True
    hits = await PriceBenchmarkRepository(db_session).search_benchmarks(
        query_text=unique_prod, query_embedding=None
    )
    assert len(hits) == 1
    assert hits[0].last_price == Decimal("19.99")


@pytest.mark.integration
@pytest.mark.asyncio
async def test_retention_service_purges_only_stale_rows_and_keeps_benchmarks(
    db_session: AsyncSession,
) -> None:
    ref_now = datetime(2030, 6, 15, 12, 0, tzinfo=UTC)
    ref_today = ref_now.date()

    user = User(
        telegram_id=int(uuid.uuid4().int % 1_000_000_000),
        display_name="Retention User",
        is_active=True,
    )
    db_session.add(user)
    await db_session.flush()

    # Old vs fresh offer (cutoff: 3 days past valid_to)
    old_offer = Offer(
        store_name="test_retention",
        product_name="Old offer",
        normalized_name="old offer",
        category="inne",
        promo_price=Decimal("5.00"),
        valid_from=ref_today - timedelta(days=10),
        valid_to=ref_today - timedelta(days=4),
        source_hash=f"old_{uuid.uuid4().hex}",
    )
    fresh_offer = Offer(
        store_name="test_retention",
        product_name="Fresh offer",
        normalized_name="fresh offer",
        category="inne",
        promo_price=Decimal("5.00"),
        valid_from=ref_today - timedelta(days=2),
        valid_to=ref_today - timedelta(days=1),
        source_hash=f"fresh_{uuid.uuid4().hex}",
    )
    # Old vs fresh pantry snapshot (cutoff: 14 days)
    old_pantry = PantrySnapshot(
        user_id=user.id,
        source_type="fridge",
        captured_at=ref_now - timedelta(days=15),
    )
    fresh_pantry = PantrySnapshot(
        user_id=user.id,
        source_type="fridge",
        captured_at=ref_now - timedelta(days=5),
    )
    # Old confirmed receipt (>120d) & stale pending (>7d) vs fresh confirmed
    old_receipt = Receipt(
        user_id=user.id,
        store_name="Lidl",
        store_normalized="lidl",
        purchased_at=ref_now - timedelta(days=125),
        total_amount=Decimal("10.00"),
        computed_sum=Decimal("10.00"),
        status="confirmed",
    )
    stale_pending = Receipt(
        user_id=user.id,
        store_name="Lidl",
        store_normalized="lidl",
        purchased_at=ref_now - timedelta(days=10),
        created_at=ref_now - timedelta(days=10),
        total_amount=Decimal("10.00"),
        computed_sum=Decimal("10.00"),
        status="pending_review",
    )
    fresh_receipt = Receipt(
        user_id=user.id,
        store_name="Lidl",
        store_normalized="lidl",
        purchased_at=ref_now - timedelta(days=30),
        total_amount=Decimal("10.00"),
        computed_sum=Decimal("10.00"),
        status="confirmed",
    )
    # Old agent run (>90d) vs fresh
    old_run = AgentRun(
        user_id=user.id,
        trigger_type="test",
        agent_name="advisor",
        model_name="test",
        created_at=ref_now - timedelta(days=95),
    )
    # Permanent benchmark must NEVER be purged
    bench = PriceBenchmark(
        normalized_name=f"keep_me_{uuid.uuid4().hex[:6]}",
        store_name="lidl",
        source_type="flyer",
        unit="szt",
        min_price=Decimal("4.99"),
        max_price=Decimal("4.99"),
        price_sum=Decimal("4.99"),
        sample_count=1,
        last_price=Decimal("4.99"),
        last_seen_at=ref_today - timedelta(days=200),
    )
    db_session.add_all(
        [
            old_offer,
            fresh_offer,
            old_pantry,
            fresh_pantry,
            old_receipt,
            stale_pending,
            fresh_receipt,
            old_run,
            bench,
        ]
    )
    await db_session.flush()

    summary = await RetentionService(db_session).purge_stale_data(today=ref_today, now=ref_now)
    assert summary.expired_offers_deleted >= 1
    assert summary.old_pantry_deleted >= 1
    assert summary.stale_pending_receipts_deleted >= 1
    assert summary.old_receipts_deleted >= 1
    assert summary.old_agent_runs_deleted >= 1

    # Fresh rows and permanent benchmark survived
    assert await db_session.get(Offer, fresh_offer.id) is not None
    assert await db_session.get(Offer, old_offer.id) is None
    assert await db_session.get(PantrySnapshot, fresh_pantry.id) is not None
    assert await db_session.get(PantrySnapshot, old_pantry.id) is None
    assert await db_session.get(Receipt, fresh_receipt.id) is not None
    assert await db_session.get(Receipt, old_receipt.id) is None
    assert await db_session.get(Receipt, stale_pending.id) is None
    still_there = await db_session.scalar(
        select(PriceBenchmark).where(PriceBenchmark.id == bench.id)
    )
    assert still_there is not None
