"""Proactive shopping briefing service (Phase 3).

Deterministically inspects each opted-in user's cadence + recent pantry snapshot,
calls `AdvisorService` ONLY when items are running low, and sends a Telegram briefing
ONLY when matching promotional deals exist (zero spam, minimal token spend).
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import Settings, get_settings
from src.core.models_registry import ModelRef
from src.db.repositories import PantryRepository, ReceiptRepository, UserRepository
from src.domain.cadence import calculate_cadence, get_restock_candidates
from src.domain.schemas import ShoppingAdviceOutput
from src.interfaces.telegram.formatters import format_proactive_briefing
from src.services.advisor_service import AdvisorService
from src.services.embeddings import EmbeddingService
from src.services.flyer_alerts import send_telegram_alert

logger = logging.getLogger(__name__)

BriefingStatus = Literal[
    "sent",
    "would_send",
    "skipped_disabled",
    "skipped_no_signals",
    "skipped_no_deals",
    "error",
]


class UserBriefingResult(BaseModel):
    """Per-user outcome of a proactive briefing run."""

    model_config = ConfigDict(frozen=True)

    telegram_id: int
    display_name: str
    status: BriefingStatus
    restock_items: list[str] = Field(default_factory=list)
    deals_count: int = 0
    error_message: str | None = None


class BriefingRunReport(BaseModel):
    """Aggregated report across all active users."""

    model_config = ConfigDict(frozen=True)

    dry_run: bool
    results: list[UserBriefingResult] = Field(default_factory=list)

    @property
    def total_sent(self) -> int:
        return sum(1 for r in self.results if r.status == "sent")

    @property
    def total_would_send(self) -> int:
        return sum(1 for r in self.results if r.status == "would_send")


class BriefingService:
    """Orchestrates proactive restock + promotion briefings for opted-in users."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        settings: Settings | None = None,
        embedding_service: EmbeddingService | None = None,
        reasoning_model: ModelRef | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._session = session
        self._settings = settings or get_settings()
        self._users = UserRepository(session)
        self._receipts = ReceiptRepository(session)
        self._pantry = PantryRepository(session)
        self._advisor = AdvisorService(
            session,
            settings=self._settings,
            embedding_service=embedding_service,
            advisor_model=reasoning_model,
        )
        self._http_client = http_client

    async def collect_restock_signals(
        self,
        user_id: uuid.UUID,
        *,
        today: date | None = None,
        due_horizon_days: int = 3,
        pantry_max_age_days: int = 7,
        max_items: int = 10,
    ) -> list[str]:
        """Deterministically gather items running low from cadence + recent pantry snapshot."""
        ref_today = today or date.today()
        seen_lower: set[str] = set()
        signals: list[str] = []

        def _add(name: str) -> None:
            clean = name.strip()
            key = clean.lower()
            if clean and key not in seen_lower and len(signals) < max_items:
                seen_lower.add(key)
                signals.append(clean)

        # 1. Recent fridge/pantry snapshot (low or empty items)
        snapshot = await self._pantry.get_latest(user_id)
        if snapshot is not None:
            age_cutoff = datetime.now(UTC) - timedelta(days=pantry_max_age_days)
            captured = snapshot.captured_at
            if captured.tzinfo is None:
                captured = captured.replace(tzinfo=UTC)
            if captured >= age_cutoff:
                for raw_item in snapshot.detected_items or []:
                    if not isinstance(raw_item, dict):
                        continue
                    level = str(raw_item.get("level", "")).lower()
                    if level in ("empty", "low"):
                        _add(str(raw_item.get("name", "")))

        # 2. Purchase cadence restock candidates (urgency >= threshold)
        ref_now = datetime(ref_today.year, ref_today.month, ref_today.day, tzinfo=UTC)
        records = await self._receipts.list_confirmed_purchase_records(user_id)
        cadence_items = calculate_cadence(records, now=ref_now)
        for cand in get_restock_candidates(cadence_items):
            _add(cand.normalized_name)

        return signals

    @staticmethod
    def build_advisor_prompt(restock_items: list[str]) -> str:
        joined = ", ".join(restock_items)
        return (
            f"Kończą mi się w domu następujące produkty: {joined}. "
            "Sprawdź aktualne gazetki promocyjne i poleć mi krótko, gdzie najlepiej je teraz kupić "
            "z uwzględnieniem mojego profilu i unikanych sklepów."
        )

    async def run_for_all_users(
        self,
        *,
        dry_run: bool = False,
        bot_token: str | None = None,
        today: date | None = None,
    ) -> BriefingRunReport:
        """Evaluate every active user and send proactive briefings to opted-in users with deals."""
        users = await self._users.list_active_users()
        token = bot_token or (
            self._settings.telegram_bot_token.get_secret_value()
            if self._settings.telegram_bot_token
            else None
        )
        results: list[UserBriefingResult] = []

        for user in users:
            if user.telegram_id is None:
                continue
            enabled = bool((user.notification_prefs or {}).get("proactive_briefing", False))
            if not enabled:
                results.append(
                    UserBriefingResult(
                        telegram_id=user.telegram_id,
                        display_name=user.display_name,
                        status="skipped_disabled",
                    )
                )
                continue

            signals = await self.collect_restock_signals(user.id, today=today)
            if not signals:
                results.append(
                    UserBriefingResult(
                        telegram_id=user.telegram_id,
                        display_name=user.display_name,
                        status="skipped_no_signals",
                    )
                )
                continue

            if dry_run:
                results.append(
                    UserBriefingResult(
                        telegram_id=user.telegram_id,
                        display_name=user.display_name,
                        status="would_send",
                        restock_items=signals,
                    )
                )
                continue

            try:
                advice: ShoppingAdviceOutput = await self._advisor.get_advice(
                    user.id,
                    self.build_advisor_prompt(signals),
                    trigger_type="cron_briefing",
                    today=today,
                )
                await self._session.commit()
            except Exception as exc:
                await self._session.rollback()
                logger.exception("Proactive advisor failed for user %s", user.id)
                results.append(
                    UserBriefingResult(
                        telegram_id=user.telegram_id,
                        display_name=user.display_name,
                        status="error",
                        restock_items=signals,
                        error_message=f"{type(exc).__name__}: {exc}",
                    )
                )
                continue

            if not advice.matched_deals:
                results.append(
                    UserBriefingResult(
                        telegram_id=user.telegram_id,
                        display_name=user.display_name,
                        status="skipped_no_deals",
                        restock_items=signals,
                    )
                )
                continue

            if not token:
                results.append(
                    UserBriefingResult(
                        telegram_id=user.telegram_id,
                        display_name=user.display_name,
                        status="error",
                        restock_items=signals,
                        deals_count=len(advice.matched_deals),
                        error_message="TELEGRAM_BOT_TOKEN is not configured",
                    )
                )
                continue

            message_html = format_proactive_briefing(advice, signals, today=today)
            sent = await send_telegram_alert(
                bot_token=token,
                chat_id=user.telegram_id,
                text=message_html,
                client=self._http_client,
            )
            results.append(
                UserBriefingResult(
                    telegram_id=user.telegram_id,
                    display_name=user.display_name,
                    status="sent" if sent else "error",
                    restock_items=signals,
                    deals_count=len(advice.matched_deals),
                    error_message=None if sent else "Telegram sendMessage failed",
                )
            )

        return BriefingRunReport(dry_run=dry_run, results=results)
