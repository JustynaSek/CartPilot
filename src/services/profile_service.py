"""Profile, cadence, stats, and user management service for Telegram/API interfaces.

Keeps all SQL repository calls and AI agent invocations out of `src/interfaces/`.
"""

import re
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.agents.profiler import synthesize_profile, update_profile_from_message
from src.core.config import Settings, get_settings
from src.core.models_registry import ModelRef, resolve_model
from src.db.models import User
from src.db.repositories import (
    AgentRunRepository,
    PantryRepository,
    PriceBenchmarkRepository,
    PriceObservation,
    ProfileRepository,
    ReceiptRepository,
    ReceiptStatus,
    UserCostRow,
    UserRepository,
)
from src.domain.cadence import calculate_cadence, get_restock_candidates
from src.domain.offer_utils import (
    MULTI_FORMAT_STORES,
    normalize_store_format,
    normalize_store_name,
)
from src.domain.schemas import CadenceItem, PantryItem, PantrySourceType, UserProfileOutput
from src.services.telemetry import run_tracked_agent

AUTO_PROFILE_REFRESH_EVERY = 5
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_STAPLE_PRODUCTS = 40


def parse_staple_products(raw_text: str) -> list[str]:
    """Parse a comma/semicolon/newline-separated list of staple products (deduplicated)."""
    parts = re.split(r"[,;\n]+", raw_text)
    seen: set[str] = set()
    cleaned: list[str] = []
    for part in parts:
        item = " ".join(part.strip().split())
        if not item:
            continue
        key = item.lower()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(item[:80])
        if len(cleaned) >= MAX_STAPLE_PRODUCTS:
            break
    return cleaned


def validate_email_address(raw_email: str) -> str:
    """Validate and normalize an email address, raising `ValueError` if invalid."""
    normalized = raw_email.strip().lower()
    if not normalized or len(normalized) > 255 or not _EMAIL_RE.match(normalized):
        raise ValueError("Podaj poprawny adres e-mail, np. jan.kowalski@gmail.com")
    return normalized


class CadenceReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    restock_candidates: list[CadenceItem] = Field(default_factory=list)
    top_items: list[CadenceItem] = Field(default_factory=list)


class StoreStat(BaseModel):
    model_config = ConfigDict(frozen=True)

    store: str
    visits: int
    total_pln: Decimal


class CategoryStat(BaseModel):
    model_config = ConfigDict(frozen=True)

    category: str
    total_pln: Decimal


class StatsReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    days: int
    total_spend_pln: Decimal
    stores: list[StoreStat] = Field(default_factory=list)
    categories: list[CategoryStat] = Field(default_factory=list)
    api_cost_usd: Decimal


class PantrySnapshotSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    source_type: PantrySourceType
    captured_at: datetime
    summary_note: str
    items: list[PantryItem] = Field(default_factory=list)


class ProfileService:
    """Business logic for `/start`, `/co_kupuje`, `/profil`, `/statystyki`, and chat updates."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        settings: Settings | None = None,
        reasoning_model: ModelRef | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._users = UserRepository(session)
        self._receipts = ReceiptRepository(session)
        self._pantry = PantryRepository(session)
        self._benchmarks = PriceBenchmarkRepository(session)
        self._profiles = ProfileRepository(session)
        self._agent_runs = AgentRunRepository(session)
        self._reasoning_model = reasoning_model

    async def register_telegram_user(
        self,
        telegram_id: int,
        display_name: str,
    ) -> tuple[User, bool]:
        """Register a Telegram user; auto-activates IDs listed in `ADMIN_TELEGRAM_IDS`."""
        is_admin = telegram_id in self._settings.admin_telegram_ids
        return await self._users.get_or_create(
            telegram_id=telegram_id,
            display_name=display_name,
            is_active=is_admin,
        )

    async def get_user_by_telegram_id(self, telegram_id: int) -> User | None:
        return await self._users.get_by_telegram_id(telegram_id)

    async def get_cadence_report(
        self,
        user_id: uuid.UUID,
        *,
        now: datetime | None = None,
    ) -> CadenceReport:
        records = await self._receipts.list_confirmed_purchase_records(user_id)
        all_items = calculate_cadence(records, now=now)
        restock = get_restock_candidates(all_items)
        top_10 = sorted(
            all_items,
            key=lambda item: (-item.purchase_count, item.avg_interval_days, item.normalized_name),
        )[:10]
        return CadenceReport(restock_candidates=restock, top_items=top_10)

    async def get_profile(self, user_id: uuid.UUID) -> UserProfileOutput:
        profile = await self._profiles.get_or_create(user_id)
        return UserProfileOutput(
            profile_markdown=profile.profile_markdown,
            preferred_stores=list(profile.preferred_stores),
            avoided_stores=list(profile.avoided_stores),
            staple_products=list(profile.staple_products),
            shopping_list=list(profile.shopping_list),
            custom_rules=[str(r) for r in profile.custom_rules],
        )

    async def refresh_profile(
        self,
        user_id: uuid.UUID,
        *,
        trigger_type: str = "telegram_chat",
    ) -> UserProfileOutput:
        """Synthesize a fresh profile from SQL aggregates while preserving manual rules."""
        current = await self.get_profile(user_id)
        stores = await self._receipts.spend_by_store(user_id)
        categories = await self._receipts.spend_by_category(user_id)
        products = await self._receipts.top_products(user_id, limit=30)

        lines = ["Sklepy (wizyty, łącznie PLN):"]
        if stores:
            for store, visits, total in stores[:10]:
                avg = total / visits if visits else Decimal("0.00")
                lines.append(f"- {store}: {visits} wizyt, łącznie {total:.2f} PLN (śr. {avg:.2f})")
        else:
            lines.append("- brak zatwierdzonych paragonów")

        lines.append("\nKategorie (łącznie PLN):")
        if categories:
            for cat, total in categories[:10]:
                lines.append(f"- {cat}: {total:.2f} PLN")
        else:
            lines.append("- brak danych")

        lines.append("\nTop 30 produktów (liczba zakupów):")
        if products:
            lines.append(", ".join(f"{name} ({cnt}x)" for name, cnt in products))
        else:
            lines.append("- brak danych")

        stats_summary = "\n".join(lines)
        model = resolve_model(self._reasoning_model, tier="reasoning", settings=self._settings)
        result = await run_tracked_agent(
            repo=self._agent_runs,
            user_id=user_id,
            trigger_type=trigger_type,
            agent_name="profiler",
            model=model,
            call=lambda: synthesize_profile(
                stats_summary,
                current_profile=current if current.profile_markdown else None,
                model=model,
            ),
        )
        output = result.output
        updates: dict[str, object] = {}
        if not output.staple_products and current.staple_products:
            updates["staple_products"] = list(current.staple_products)
        if not output.shopping_list and current.shopping_list:
            updates["shopping_list"] = list(current.shopping_list)
        if updates:
            output = output.model_copy(update=updates)
        await self._profiles.save_profile(user_id, output, reset_counter=True)
        return output

    async def maybe_auto_refresh_profile(self, user_id: uuid.UUID) -> bool:
        """Refresh profile automatically every `AUTO_PROFILE_REFRESH_EVERY` confirmed receipts."""
        profile = await self._profiles.get_or_create(user_id)
        if profile.receipts_since_last_update < AUTO_PROFILE_REFRESH_EVERY:
            return False
        await self.refresh_profile(user_id, trigger_type="telegram_photo")
        return True

    async def update_profile_from_chat(
        self,
        user_id: uuid.UUID,
        user_message: str,
        *,
        trigger_type: str = "telegram_chat",
    ) -> UserProfileOutput:
        """Apply a natural-language preference update from Telegram chat."""
        current = await self.get_profile(user_id)
        model = resolve_model(self._reasoning_model, tier="reasoning", settings=self._settings)
        result = await run_tracked_agent(
            repo=self._agent_runs,
            user_id=user_id,
            trigger_type=trigger_type,
            agent_name="profiler",
            model=model,
            call=lambda: update_profile_from_message(
                user_message=user_message,
                current_profile=current,
                model=model,
            ),
        )
        output = result.output
        if not output.shopping_list and current.shopping_list:
            output = output.model_copy(update={"shopping_list": list(current.shopping_list)})
        await self._profiles.save_profile(user_id, output, reset_counter=False)
        return output

    async def get_stats(
        self,
        user_id: uuid.UUID,
        *,
        days: int = 30,
        now: datetime | None = None,
    ) -> StatsReport:
        reference_now = now or datetime.now(UTC)
        since = reference_now - timedelta(days=days)

        total_spend = await self._receipts.sum_confirmed_spend_last_days(user_id, since=since)
        raw_stores = await self._receipts.spend_by_store(user_id, since=since)
        raw_categories = await self._receipts.spend_by_category(user_id, since=since)
        api_cost = await self._agent_runs.sum_cost_last_days(user_id, days=days, now=reference_now)

        return StatsReport(
            days=days,
            total_spend_pln=total_spend,
            stores=[StoreStat(store=s, visits=v, total_pln=t) for s, v, t in raw_stores[:8]],
            categories=[CategoryStat(category=c, total_pln=t) for c, t in raw_categories[:8]],
            api_cost_usd=api_cost,
        )

    async def get_latest_pantry_snapshot(
        self,
        user_id: uuid.UUID,
    ) -> PantrySnapshotSummary | None:
        """Return the user's most recent fridge/pantry snapshot if available."""
        snap = await self._pantry.get_latest(user_id)
        if snap is None:
            return None
        parsed_items: list[PantryItem] = []
        for raw in snap.detected_items or []:
            if isinstance(raw, dict):
                try:
                    parsed_items.append(PantryItem.model_validate(raw))
                except Exception:
                    continue
        return PantrySnapshotSummary(
            source_type=snap.source_type,  # type: ignore[arg-type]
            captured_at=snap.captured_at,
            summary_note=snap.summary_note or "",
            items=parsed_items,
        )

    async def set_receipt_status(
        self,
        user_id: uuid.UUID,
        receipt_id: uuid.UUID,
        status: ReceiptStatus,
    ) -> bool:
        """Confirm a receipt (recording price benchmarks) or immediately delete when rejected."""
        if status == "rejected":
            return await self._receipts.delete_for_user(receipt_id, user_id)

        loaded = await self._receipts.get_with_items_for_user(receipt_id, user_id)
        if loaded is None:
            return False
        receipt, items = loaded
        was_confirmed = receipt.status == "confirmed"

        updated = await self._receipts.update_status(receipt_id, user_id, status)
        if updated is None:
            return False

        if status == "confirmed" and not was_confirmed:
            await self._profiles.increment_receipts_counter(user_id)
            observed_day = receipt.purchased_at.date()
            observations: list[PriceObservation] = []
            for item in items:
                eff_price = (
                    item.unit_price
                    if item.unit_price is not None and item.unit_price > Decimal("0")
                    else (
                        item.total_price / item.quantity
                        if item.quantity > Decimal("0")
                        else item.total_price
                    )
                )
                if eff_price > Decimal("0"):
                    observations.append(
                        PriceObservation(
                            normalized_name=item.normalized_name,
                            store_name=receipt.store_normalized,
                            source_type="receipt",
                            unit=item.unit,
                            price=eff_price,
                            observed_at=observed_day,
                            embedding=list(item.embedding) if item.embedding is not None else None,
                        )
                    )
            await self._benchmarks.record_observations(observations)
        return True

    async def is_briefing_enabled(self, user_id: uuid.UUID) -> bool:
        """Return whether proactive shopping briefings are enabled for `user_id`."""
        user = await self._users.get_by_id(user_id)
        if user is None or not user.notification_prefs:
            return False
        return bool(user.notification_prefs.get("proactive_briefing", False))

    async def set_briefing_enabled(self, user_id: uuid.UUID, enabled: bool) -> bool:
        """Enable or disable proactive shopping briefings in `users.notification_prefs`."""
        merged = await self._users.update_notification_prefs(
            user_id, {"proactive_briefing": enabled}
        )
        return bool(merged.get("proactive_briefing", False))

    async def get_email_settings(self, user_id: uuid.UUID) -> tuple[str | None, bool]:
        """Return `(email, email_digest_enabled)` for `user_id`."""
        user = await self._users.get_by_id(user_id)
        if user is None:
            return None, False
        enabled = bool((user.notification_prefs or {}).get("email_digest", False))
        return user.email, enabled

    async def set_email_address(
        self,
        user_id: uuid.UUID,
        raw_email: str,
        *,
        auto_enable: bool = True,
    ) -> tuple[str, bool]:
        """Validate and save user's email address; optionally enables post-flyer email digest."""
        normalized = validate_email_address(raw_email)
        await self._users.set_email(user_id, normalized)
        if auto_enable:
            merged = await self._users.update_notification_prefs(user_id, {"email_digest": True})
            return normalized, bool(merged.get("email_digest", True))
        _, enabled = await self.get_email_settings(user_id)
        return normalized, enabled

    async def set_email_digest_enabled(self, user_id: uuid.UUID, enabled: bool) -> bool:
        """Enable or disable post-flyer email digests in `users.notification_prefs`."""
        merged = await self._users.update_notification_prefs(user_id, {"email_digest": enabled})
        return bool(merged.get("email_digest", False))

    async def set_staple_products(
        self,
        user_id: uuid.UUID,
        staple_products: list[str],
    ) -> UserProfileOutput:
        """Deterministically replace the user's staple products list."""
        cleaned = parse_staple_products("\n".join(staple_products))
        await self._profiles.set_staple_products(user_id, cleaned)
        return await self.get_profile(user_id)

    async def set_shopping_list(
        self,
        user_id: uuid.UUID,
        shopping_list: list[str],
    ) -> list[str]:
        """Deterministically replace the user's 'running low / shopping list' items."""
        cleaned = parse_staple_products("\n".join(shopping_list))
        await self._profiles.set_shopping_list(user_id, cleaned)
        return cleaned

    async def set_display_name(self, user_id: uuid.UUID, display_name: str) -> str:
        """Update the user's display name (used in Web UI header and emails)."""
        user = await self._users.set_display_name(user_id, display_name)
        return user.display_name

    async def update_profile_direct(
        self,
        user_id: uuid.UUID,
        *,
        preferred_stores: list[str] | None = None,
        avoided_stores: list[str] | None = None,
        staple_products: list[str] | None = None,
        shopping_list: list[str] | None = None,
        custom_rules: list[str] | None = None,
        profile_markdown: str | None = None,
    ) -> UserProfileOutput:
        """Deterministically update structured profile fields (zero LLM cost, for Web UI)."""
        current = await self.get_profile(user_id)

        def _norm_stores(stores: list[str]) -> list[str]:
            seen: set[str] = set()
            result: list[str] = []
            for raw in stores:
                norm = normalize_store_name(raw)
                if norm and norm not in seen:
                    seen.add(norm)
                    result.append(norm)
            return result

        updated = UserProfileOutput(
            profile_markdown=(
                profile_markdown.strip()
                if profile_markdown is not None
                else current.profile_markdown
            ),
            preferred_stores=(
                _norm_stores(preferred_stores)
                if preferred_stores is not None
                else current.preferred_stores
            ),
            avoided_stores=(
                _norm_stores(avoided_stores)
                if avoided_stores is not None
                else current.avoided_stores
            ),
            staple_products=(
                parse_staple_products("\n".join(staple_products))
                if staple_products is not None
                else current.staple_products
            ),
            shopping_list=(
                parse_staple_products("\n".join(shopping_list))
                if shopping_list is not None
                else current.shopping_list
            ),
            custom_rules=(
                [r.strip() for r in custom_rules if r.strip()]
                if custom_rules is not None
                else current.custom_rules
            ),
        )
        await self._profiles.save_profile(user_id, updated, reset_counter=False)
        return updated

    async def get_family_cost_breakdown(
        self,
        *,
        days: int = 30,
        now: datetime | None = None,
    ) -> list[UserCostRow]:
        """Owner-only per-user + background API cost summary for the last `days` days."""
        return await self._agent_runs.cost_breakdown_by_user(days=days, now=now)

    async def set_store_format_preference(
        self,
        user_id: uuid.UUID,
        store_name: str,
        store_format: str,
    ) -> UserProfileOutput:
        """Deterministically save/replace a multi-format chain preference in `custom_rules`."""
        norm_store = normalize_store_name(store_name)
        norm_fmt = "wszystkie" if store_format.strip().lower() == "all" else (
            normalize_store_format(store_format) or "wszystkie"
        )
        prefix = f"format sklepu {norm_store}:"
        current = await self.get_profile(user_id)
        kept_rules = [
            rule for rule in current.custom_rules if not rule.strip().lower().startswith(prefix)
        ]
        kept_rules.append(f"Format sklepu {norm_store}: {norm_fmt}")
        updated = UserProfileOutput(
            profile_markdown=current.profile_markdown,
            preferred_stores=current.preferred_stores,
            avoided_stores=current.avoided_stores,
            staple_products=current.staple_products,
            shopping_list=current.shopping_list,
            custom_rules=kept_rules,
        )
        await self._profiles.save_profile(user_id, updated, reset_counter=False)
        return updated

    async def find_unconfigured_multi_format_stores(
        self,
        user_id: uuid.UUID,
        store_names: list[str],
    ) -> list[str]:
        """Return multi-format chains in `store_names` that lack a format rule in user profile."""
        candidates: list[str] = []
        seen: set[str] = set()
        for raw in store_names:
            norm = normalize_store_name(raw)
            if norm in MULTI_FORMAT_STORES and norm not in seen:
                seen.add(norm)
                candidates.append(norm)
        if not candidates:
            return []

        profile = await self.get_profile(user_id)
        avoided = {normalize_store_name(s) for s in profile.avoided_stores}
        rules_lower = [r.strip().lower() for r in profile.custom_rules]
        md_lower = profile.profile_markdown.lower()

        unconfigured: list[str] = []
        for store in candidates:
            if store in avoided:
                continue
            prefix = f"format sklepu {store}:"
            has_rule = any(r.startswith(prefix) for r in rules_lower)
            # Also skip asking if the user already mentioned a specific format of this store in text
            formats = MULTI_FORMAT_STORES[store]
            mentioned_in_profile = any(
                (store in r and any(fmt in r for fmt in formats)) for r in rules_lower
            ) or (store in md_lower and any(fmt in md_lower for fmt in formats))
            if not has_rule and not mentioned_in_profile:
                unconfigured.append(store)
        return unconfigured
