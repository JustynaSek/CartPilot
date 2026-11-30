"""Unit tests for Telegram HTML formatters, inline keyboards, middlewares, and dispatcher."""

import asyncio
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

from src.domain.receipt_math import ReceiptValidationResult
from src.domain.schemas import (
    CadenceItem,
    ImageClassification,
    PantryExtraction,
    PantryItem,
    ReceiptExtraction,
    ReceiptItemExtraction,
    UserProfileOutput,
)
from src.interfaces.telegram.bot import create_dispatcher
from src.interfaces.telegram.formatters import (
    format_cadence_report,
    format_ingestion_outcome,
    format_profile,
    format_stats,
)
from src.interfaces.telegram.keyboards import (
    ProfileActionCallback,
    ReceiptReviewCallback,
    profile_keyboard,
    receipt_review_keyboard,
)
from src.interfaces.telegram.middlewares import UserLockMiddleware
from src.services.ingestion_service import IngestionOutcome
from src.services.profile_service import CadenceReport, CategoryStat, StatsReport, StoreStat


def test_format_ingestion_outcomes_and_html_escaping() -> None:
    limit_text = format_ingestion_outcome(
        IngestionOutcome(status="daily_limit_exceeded", daily_used=15, daily_limit=15)
    )
    assert "15/15" in limit_text

    unsupported_text = format_ingestion_outcome(
        IngestionOutcome(
            status="unsupported",
            classification=ImageClassification(
                image_type="unsupported", confidence=0.9, reason="To <selfie>"
            ),
        )
    )
    assert "&lt;selfie&gt;" in unsupported_text

    pantry_text = format_ingestion_outcome(
        IngestionOutcome(
            status="pantry_saved",
            pantry=PantryExtraction(
                source_type="fridge",
                items=[PantryItem(name="mleko 2%", category="nabial", level="low")],
                summary_note="Kończy się mleko.",
            ),
        )
    )
    assert "Lodówka" in pantry_text
    assert "mleko 2%" in pantry_text

    pending_text = format_ingestion_outcome(
        IngestionOutcome(
            status="receipt_pending_review",
            receipt_id=uuid.uuid4(),
            receipt=ReceiptExtraction(
                store_name="Lidl",
                purchased_at=datetime(2026, 11, 20, 14, 0, tzinfo=UTC),
                total_amount=Decimal("50.00"),
                items=[
                    ReceiptItemExtraction(
                        raw_name="CHLEB",
                        normalized_name="chleb",
                        category="pieczywo",
                        total_price=Decimal("10.00"),
                    )
                ],
            ),
            validation=ReceiptValidationResult(
                is_valid=False,
                computed_sum=Decimal("10.00"),
                sum_diff=Decimal("40.00"),
                errors=["Różnica 40.00 PLN"],
                reflection_feedback="Różnica 40.00 PLN",
            ),
            reflection_used=True,
        )
    )
    assert "wymaga potwierdzenia" in pending_text
    assert "40.00 PLN" in pending_text
    assert "chleb" in pending_text

    confirmed_text = format_ingestion_outcome(
        IngestionOutcome(
            status="receipt_confirmed",
            receipt_id=uuid.uuid4(),
            receipt=ReceiptExtraction(
                store_name="Lidl",
                purchased_at=datetime(2026, 11, 20, 14, 0, tzinfo=UTC),
                total_amount=Decimal("14.87"),
                items=[
                    ReceiptItemExtraction(
                        raw_name="POM. MALIN. LUZ",
                        normalized_name="pomidor malinowy",
                        category="warzywa",
                        quantity=Decimal("0.452"),
                        unit="kg",
                        total_price=Decimal("9.04"),
                    ),
                    ReceiptItemExtraction(
                        raw_name="BANANY",
                        normalized_name="banany",
                        category="owoce",
                        discount_amount=Decimal("2.00"),
                        total_price=Decimal("5.83"),
                    ),
                ],
            ),
            validation=ReceiptValidationResult(
                is_valid=True,
                computed_sum=Decimal("14.87"),
                sum_diff=Decimal("0.00"),
            ),
        )
    )
    assert "Odczytane pozycje" in confirmed_text
    assert "pomidor malinowy (0.452 kg) — <b>9.04 PLN</b>" in confirmed_text
    assert "banany — <b>5.83 PLN</b> <i>(rabat -2.00)</i>" in confirmed_text


def test_format_cadence_profile_and_stats() -> None:
    empty = format_cadence_report(CadenceReport())
    assert "Za mało danych" in empty

    item = CadenceItem(
        normalized_name="mleko 2%",
        category="nabial",
        purchase_count=4,
        avg_interval_days=5.0,
        days_since_last=4.5,
        urgency_ratio=0.9,
        last_purchased_at=datetime(2026, 11, 20, 12, 0, tzinfo=UTC),
    )
    cadence_text = format_cadence_report(CadenceReport(restock_candidates=[item], top_items=[item]))
    assert "mleko 2%" in cadence_text
    assert "4x" in cadence_text

    prof_text = format_profile(
        UserProfileOutput(
            profile_markdown="Kupuje w Lidlu.",
            preferred_stores=["lidl"],
            avoided_stores=["biedronka"],
            custom_rules=["bez słodyczy"],
        )
    )
    assert "lidl" in prof_text
    assert "biedronka" in prof_text
    assert "bez słodyczy" in prof_text

    stats_text = format_stats(
        StatsReport(
            days=30,
            total_spend_pln=Decimal("245.50"),
            stores=[StoreStat(store="lidl", visits=2, total_pln=Decimal("245.50"))],
            categories=[CategoryStat(category="nabial", total_pln=Decimal("45.50"))],
            api_cost_usd=Decimal("0.0123"),
        )
    )
    assert "245.50 PLN" in stats_text
    assert "$0.0123" in stats_text


def test_keyboards_callback_data_roundtrip_and_dispatcher() -> None:
    rid = uuid.uuid4()
    kb = receipt_review_keyboard(rid)
    buttons = kb.inline_keyboard[0]
    assert len(buttons) == 2
    assert buttons[0].callback_data is not None
    unpacked = ReceiptReviewCallback.unpack(buttons[0].callback_data)
    assert unpacked.action == "confirm"
    assert unpacked.receipt_id == str(rid)

    prof_btn = profile_keyboard().inline_keyboard[0][0]
    assert prof_btn.callback_data is not None
    assert ProfileActionCallback.unpack(prof_btn.callback_data).action == "refresh"

    dp = create_dispatcher()
    assert len(dp.sub_routers) == 1


async def test_user_lock_middleware_serializes_same_user_only() -> None:
    mw = UserLockMiddleware()
    order: list[str] = []

    async def slow_handler(event: Any, _data: dict[str, Any]) -> None:
        order.append(f"start:{event.tag}")
        await asyncio.sleep(0.03)
        order.append(f"end:{event.tag}")

    ev1 = SimpleNamespace(from_user=SimpleNamespace(id=100), tag="u1-msg1")
    ev2 = SimpleNamespace(from_user=SimpleNamespace(id=100), tag="u1-msg2")
    ev_other = SimpleNamespace(from_user=SimpleNamespace(id=200), tag="u2-msg1")

    await asyncio.gather(
        mw(slow_handler, ev1, {}),  # type: ignore[arg-type]
        mw(slow_handler, ev2, {}),  # type: ignore[arg-type]
        mw(slow_handler, ev_other, {}),  # type: ignore[arg-type]
    )

    # Same user's second message MUST NOT start before the first one finishes
    assert order.index("end:u1-msg1") < order.index("start:u1-msg2")
    # Different user runs concurrently without waiting for u1-msg2
    assert order.index("start:u2-msg1") < order.index("end:u1-msg1")
