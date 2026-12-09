"""Personalized post-flyer email digest service.

Triggered after automated flyer sync when new flyers arrive (`total_ingested > 0`).
Uses the user's `staple_products`, receipt cadence / pantry signals, and preferred
stores to ask `AdvisorService` where it's worth shopping today, then renders a
clean mobile-friendly HTML + plain-text email via the configured `EmailProvider`.
"""

from __future__ import annotations

import logging
import re
import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from html import escape
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import Settings, get_settings
from src.core.models_registry import ModelRef
from src.db.repositories import ProfileRepository, UserRepository
from src.domain.offer_utils import format_store_label
from src.domain.schemas import MatchedDeal, ShoppingAdviceOutput
from src.providers.email import EmailProvider, OutgoingEmail, create_email_provider
from src.services.advisor_service import AdvisorService
from src.services.briefing_service import BriefingService
from src.services.embeddings import EmbeddingService

logger = logging.getLogger(__name__)

EmailDigestStatus = Literal[
    "sent",
    "would_send",
    "skipped_disabled",
    "skipped_no_email",
    "skipped_no_deals",
    "skipped_no_provider",
    "error",
]


class UserEmailDigestResult(BaseModel):
    """Per-user outcome of a post-flyer email digest run."""

    model_config = ConfigDict(frozen=True)

    user_id: uuid.UUID
    display_name: str
    email: str | None = None
    status: EmailDigestStatus
    deals_count: int = 0
    error_message: str | None = None


class EmailDigestReport(BaseModel):
    """Aggregated report across all evaluated users for a post-flyer email run."""

    model_config = ConfigDict(frozen=True)

    dry_run: bool
    new_stores: list[str] = Field(default_factory=list)
    results: list[UserEmailDigestResult] = Field(default_factory=list)

    @property
    def total_sent(self) -> int:
        return sum(1 for r in self.results if r.status == "sent")

    @property
    def total_would_send(self) -> int:
        return sum(1 for r in self.results if r.status == "would_send")


def _pretty_store_list(stores: Sequence[str]) -> str | None:
    unique: list[str] = []
    seen: set[str] = set()
    for raw in stores:
        label = raw.replace("_", " ").strip().title()
        key = label.lower()
        if label and key not in seen:
            seen.add(key)
            unique.append(label)
    if not unique:
        return None
    if len(unique) <= 3:
        return ", ".join(unique)
    return f"{', '.join(unique[:3])} (+{len(unique) - 3})"


def _format_pln(amount: object) -> str:
    return f"{amount:.2f}".replace(".", ",") + " zł"


_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")


def _safe_bold_html(text: str) -> str:
    """Escape HTML first, then convert `**bold**` markers to `<strong>` safely."""
    return _BOLD_RE.sub(r"<strong>\1</strong>", escape(text))


def _strip_bold_markers(text: str) -> str:
    return _BOLD_RE.sub(r"\1", text)


def render_new_flyers_email(
    *,
    recipient_email: str,
    display_name: str,
    advice: ShoppingAdviceOutput,
    new_stores: Sequence[str],
    staple_products: Sequence[str] = (),
    shopping_list: Sequence[str] = (),
    today: date | None = None,
) -> OutgoingEmail:
    """Render a clean mobile-first HTML + plain-text digest email for new flyers."""
    ref_day = today or date.today()
    stores_label = _pretty_store_list(new_stores)
    if stores_label:
        subject = f"🛒 CartPilot: Nowe gazetki ({stores_label}) — po co i gdzie jechać"
        heading = f"🛒 Nowe gazetki: {stores_label}"
        intro_text = f"Pojawiły się nowe gazetki: {stores_label} ({ref_day.strftime('%d.%m.%Y')})."
    else:
        subject = "🛒 CartPilot: Nowe gazetki promocyjne — po co i gdzie jechać"
        heading = "🛒 Nowe gazetki promocyjne"
        intro_text = f"Zaktualizowały się gazetki promocyjne ({ref_day.strftime('%d.%m.%Y')})."

    # Group matched deals by (store_name, store_format)
    by_store: dict[tuple[str, str], list[MatchedDeal]] = defaultdict(list)
    for deal in advice.matched_deals[:16]:
        by_store[(deal.store_name, deal.store_format)].append(deal)

    # --- Plain-text body ---
    text_lines = [
        f"Cześć {display_name}!",
        "",
        intro_text,
        "",
        _strip_bold_markers(advice.summary_text),
    ]
    if advice.highlights:
        text_lines.append("")
        for hl in advice.highlights:
            text_lines.append(f"• {_strip_bold_markers(hl)}")
    if shopping_list:
        text_lines.extend(["", f"Pilnie kończy się w domu: {', '.join(shopping_list[:15])}"])
    if staple_products:
        text_lines.extend(["", f"Twoje stałe produkty: {', '.join(staple_products[:12])}"])

    for (store, fmt), deals in by_store.items():
        text_lines.extend(["", f"=== {format_store_label(store, fmt).upper()} ==="])
        for deal in deals:
            is_upcoming = deal.valid_from is not None and deal.valid_from > ref_day
            prefix = "[WKRÓTCE] " if is_upcoming else "- "
            price_parts: list[str] = []
            if deal.promo_price is not None:
                price_parts.append(_format_pln(deal.promo_price))
            if deal.unit_price_text:
                price_parts.append(f"({deal.unit_price_text})")
            date_part = ""
            if is_upcoming and deal.valid_from is not None:
                date_part = f" [od {deal.valid_from.strftime('%d.%m')}]"
            elif deal.valid_to is not None:
                date_part = f" [do {deal.valid_to.strftime('%d.%m')}]"
            price_str = f" — {' '.join(price_parts)}" if price_parts else ""
            text_lines.append(f"{prefix}{deal.product_name}{price_str}{date_part}")
            if deal.conditions:
                text_lines.append(f"  Warunek: {deal.conditions}")
            if deal.comparison_note:
                text_lines.append(f"  Ocena: {deal.comparison_note}")

    if advice.avoided_store_note:
        text_lines.extend(["", f"Uwaga: {advice.avoided_store_note}"])

    text_lines.extend(
        [
            "",
            "---",
            "Zarządzaj stałymi produktami (/stale) lub mailami (/powiadomienia) w CartPilot.",
        ]
    )

    # --- Responsive HTML body (inline CSS for Gmail / Apple Mail / Outlook) ---
    store_blocks: list[str] = []
    for (store, fmt), deals in by_store.items():
        store_title = escape(format_store_label(store, fmt).upper())
        rows_html: list[str] = []
        for deal in deals:
            is_upcoming = deal.valid_from is not None and deal.valid_from > ref_day
            badge = (
                '<span style="display:inline-block;background:#fef3c7;color:#92400e;'
                'font-size:11px;font-weight:600;padding:2px 6px;border-radius:4px;'
                'margin-right:6px;">WKRÓTCE</span>'
                if is_upcoming
                else ""
            )
            price_html = ""
            if deal.promo_price is not None:
                price_html = (
                    f'<strong style="color:#047857;font-size:15px;">'
                    f"{_format_pln(deal.promo_price)}</strong>"
                )
            if deal.unit_price_text:
                price_html += (
                    f' <span style="color:#6b7280;font-size:12px;">'
                    f"({escape(deal.unit_price_text)})</span>"
                )
            date_label = ""
            if is_upcoming and deal.valid_from is not None:
                date_label = f"od {deal.valid_from.strftime('%d.%m')}"
            elif deal.valid_to is not None:
                date_label = f"do {deal.valid_to.strftime('%d.%m')}"
            date_html = (
                f' <span style="color:#6b7280;font-size:12px;">· {date_label}</span>'
                if date_label
                else ""
            )

            sub_bits: list[str] = []
            if deal.conditions:
                sub_bits.append(
                    f'<div style="color:#4b5563;font-size:12px;margin-top:2px;">'
                    f"↳ <em>{escape(deal.conditions)}</em></div>"
                )
            if deal.comparison_note:
                sub_bits.append(
                    f'<div style="color:#1f2937;font-size:12px;margin-top:2px;">'
                    f"↳ {escape(deal.comparison_note)}</div>"
                )

            rows_html.append(
                '<li style="padding:8px 0;border-bottom:1px solid #f3f4f6;">'
                f'<div>{badge}<strong>{escape(deal.product_name)}</strong>'
                f"{(' — ' + price_html) if price_html else ''}{date_html}</div>"
                f"{''.join(sub_bits)}"
                "</li>"
            )

        store_blocks.append(
            '<div style="background:#ffffff;border:1px solid #e5e7eb;border-radius:10px;'
            'padding:14px 16px;margin-bottom:14px;">'
            f'<div style="font-size:13px;font-weight:700;letter-spacing:0.4px;color:#111827;'
            f'margin-bottom:6px;">🏪 {store_title}</div>'
            '<ul style="list-style:none;padding:0;margin:0;">'
            f"{''.join(rows_html)}"
            "</ul></div>"
        )

    urgent_banner = ""
    if shopping_list:
        urgent_text = escape(", ".join(shopping_list[:15]))
        urgent_banner = (
            '<div style="background:#fef3c7;border:1px solid #fde68a;border-radius:8px;'
            'padding:10px 12px;margin:14px 0 8px;font-size:13px;color:#92400e;">'
            f"<strong>📝 Pilnie kończy się w domu:</strong> {urgent_text}"
            "</div>"
        )

    staples_banner = ""
    if staple_products:
        staples_text = escape(", ".join(staple_products[:12]))
        staples_banner = (
            '<div style="background:#f0fdf4;border:1px solid #bbf7d0;border-radius:8px;'
            'padding:10px 12px;margin:8px 0 14px;font-size:13px;color:#166534;">'
            f"<strong>🧺 Twoje stałe produkty:</strong> {staples_text}"
            "</div>"
        )

    avoided_html = ""
    if advice.avoided_store_note:
        tip_lines = [
            f'<li style="margin:4px 0;">{_safe_bold_html(line.strip())}</li>'
            for line in advice.avoided_store_note.splitlines()
            if line.strip()
        ]
        avoided_html = (
            '<div style="background:#fffbeb;border:1px solid #fde68a;border-radius:8px;'
            'padding:12px 14px;margin-top:14px;font-size:13px;color:#78350f;">'
            '<div style="font-weight:700;margin-bottom:4px;">💡 Warto wiedzieć</div>'
            f'<ul style="list-style:none;padding:0;margin:0;">{"".join(tip_lines)}</ul>'
            "</div>"
        )

    highlights_html = ""
    if advice.highlights:
        hl_rows = "".join(
            f'<li style="margin:6px 0;">• {_safe_bold_html(hl.strip())}</li>'
            for hl in advice.highlights
            if hl.strip()
        )
        highlights_html = (
            '<ul style="list-style:none;padding:10px 0 0;margin:10px 0 0;'
            'border-top:1px solid #bfdbfe;font-size:14px;color:#1e3a8a;">'
            f"{hl_rows}</ul>"
        )

    summary_paragraphs = "".join(
        f'<p style="margin:0 0 8px;">{_safe_bold_html(part.strip())}</p>'
        for part in advice.summary_text.splitlines()
        if part.strip()
    )

    html_body = (
        "<!DOCTYPE html><html lang='pl'><head><meta charset='utf-8'></head>"
        '<body style="margin:0;padding:16px;background:#f9fafb;'
        'font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif;'
        'color:#111827;line-height:1.5;">'
        '<div style="max-width:600px;margin:0 auto;">'
        '<div style="background:#111827;color:#ffffff;padding:18px 20px;'
        'border-radius:12px 12px 0 0;">'
        '<div style="font-size:12px;color:#9ca3af;text-transform:uppercase;'
        f'letter-spacing:0.6px;">CartPilot · {ref_day.strftime("%d.%m.%Y")}</div>'
        f'<h1 style="margin:6px 0 0;font-size:20px;font-weight:700;">'
        f"{escape(heading)}</h1>"
        "</div>"
        '<div style="background:#ffffff;padding:18px 20px;border:1px solid #e5e7eb;'
        'border-top:none;border-radius:0 0 12px 12px;">'
        f'<p style="margin:0 0 12px;font-size:15px;">Cześć <strong>{escape(display_name)}'
        "</strong>! Oto szybkie podsumowanie, gdzie i po co warto teraz pojechać:</p>"
        '<div style="background:#eff6ff;border-left:4px solid #2563eb;padding:12px 14px;'
        'border-radius:6px;margin-bottom:14px;font-size:15px;color:#1e3a8a;">'
        f"{summary_paragraphs}"
        f"{highlights_html}"
        "</div>"
        f"{urgent_banner}"
        f"{staples_banner}"
        f"{''.join(store_blocks)}"
        f"{avoided_html}"
        '<hr style="border:none;border-top:1px solid #e5e7eb;margin:20px 0 12px;">'
        '<p style="font-size:12px;color:#6b7280;margin:0;">'
        "Chcesz dopisać stałe produkty? Użyj <code>/stale</code> w bocie CartPilot. "
        "Aby wyłączyć maile, użyj <code>/powiadomienia</code>."
        "</p></div></div></body></html>"
    )

    return OutgoingEmail(
        to=recipient_email,
        subject=subject,
        html_body=html_body,
        text_body="\n".join(text_lines),
    )


class EmailDigestService:
    """Orchestrates personalized email digests right after new flyers are ingested."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        settings: Settings | None = None,
        embedding_service: EmbeddingService | None = None,
        reasoning_model: ModelRef | None = None,
        email_provider: EmailProvider | None = None,
    ) -> None:
        self._session = session
        self._settings = settings or get_settings()
        self._users = UserRepository(session)
        self._profiles = ProfileRepository(session)
        self._briefing = BriefingService(
            session,
            settings=self._settings,
            embedding_service=embedding_service,
            reasoning_model=reasoning_model,
        )
        self._advisor = AdvisorService(
            session,
            settings=self._settings,
            embedding_service=embedding_service,
            advisor_model=reasoning_model,
        )
        self._email_provider = email_provider or create_email_provider(self._settings)

    async def send_new_flyers_digest(
        self,
        *,
        new_stores: Sequence[str],
        dry_run: bool = False,
        today: date | None = None,
        only_telegram_id: int | None = None,
    ) -> EmailDigestReport:
        """Evaluate opted-in users and email them personalized deals from newly arrived flyers."""
        ref_day = today or date.today()
        normalized_stores = sorted({s.strip().lower() for s in new_stores if s.strip()})
        users = await self._users.list_active_users()
        if only_telegram_id is not None:
            users = [u for u in users if u.telegram_id == only_telegram_id]

        results: list[UserEmailDigestResult] = []
        for user in users:
            prefs = user.notification_prefs or {}
            if not prefs.get("email_digest", False):
                results.append(
                    UserEmailDigestResult(
                        user_id=user.id,
                        display_name=user.display_name,
                        email=user.email,
                        status="skipped_disabled",
                    )
                )
                continue

            if not user.email:
                results.append(
                    UserEmailDigestResult(
                        user_id=user.id,
                        display_name=user.display_name,
                        email=None,
                        status="skipped_no_email",
                    )
                )
                continue

            if dry_run:
                results.append(
                    UserEmailDigestResult(
                        user_id=user.id,
                        display_name=user.display_name,
                        email=user.email,
                        status="would_send",
                    )
                )
                continue

            if self._email_provider is None:
                results.append(
                    UserEmailDigestResult(
                        user_id=user.id,
                        display_name=user.display_name,
                        email=user.email,
                        status="skipped_no_provider",
                        error_message="Brak konfiguracji SMTP / Resend w zmiennych środowiskowych.",
                    )
                )
                continue

            try:
                profile = await self._profiles.get_or_create(user.id)
                staples = list(profile.staple_products)
                shopping_list = list(getattr(profile, "shopping_list", []) or [])
                restock = await self._briefing.collect_restock_signals(user.id, today=ref_day)

                prompt = _build_digest_prompt(
                    new_stores=normalized_stores,
                    shopping_list=shopping_list,
                    staple_products=staples,
                    restock_items=restock,
                )
                advice = await self._advisor.get_advice(
                    user.id,
                    prompt,
                    today=ref_day,
                    trigger_type="email_digest",
                )
                await self._session.commit()

                if not advice.matched_deals:
                    results.append(
                        UserEmailDigestResult(
                            user_id=user.id,
                            display_name=user.display_name,
                            email=user.email,
                            status="skipped_no_deals",
                        )
                    )
                    continue

                email_msg = render_new_flyers_email(
                    recipient_email=user.email,
                    display_name=user.display_name,
                    advice=advice,
                    new_stores=normalized_stores,
                    staple_products=staples,
                    shopping_list=shopping_list,
                    today=ref_day,
                )
                await self._email_provider.send(email_msg)
                results.append(
                    UserEmailDigestResult(
                        user_id=user.id,
                        display_name=user.display_name,
                        email=user.email,
                        status="sent",
                        deals_count=len(advice.matched_deals),
                    )
                )
            except Exception as exc:
                logger.exception("Email digest failed for user %s", user.id)
                await self._session.rollback()
                results.append(
                    UserEmailDigestResult(
                        user_id=user.id,
                        display_name=user.display_name,
                        email=user.email,
                        status="error",
                        error_message=f"{type(exc).__name__}: {exc}",
                    )
                )

        return EmailDigestReport(
            dry_run=dry_run,
            new_stores=normalized_stores,
            results=results,
        )


def _build_digest_prompt(
    *,
    new_stores: Sequence[str],
    shopping_list: Sequence[str] = (),
    staple_products: Sequence[str],
    restock_items: Sequence[str],
) -> str:
    """Build a focused Advisor prompt prioritizing user's running-low list, then staples."""
    stores_part = (
        f"Właśnie weszły nowe gazetki dla sieci: {', '.join(new_stores)}. "
        if new_stores
        else "Właśnie zaktualizowały się gazetki promocyjne. "
    )

    def _dedupe(items: Sequence[str], exclude: set[str]) -> list[str]:
        out: list[str] = []
        for item in items:
            cleaned = item.strip()
            key = cleaned.lower()
            if cleaned and key not in exclude:
                exclude.add(key)
                out.append(cleaned)
        return out

    seen: set[str] = set()
    urgent = _dedupe(shopping_list, seen)
    secondary = _dedupe([*staple_products, *restock_items], seen)

    if urgent and secondary:
        items_part = (
            "PRIORYTET #1 — te produkty właśnie kończą się u mnie w domu i bardzo zależy mi na "
            f"sprawdzeniu na nie promocji w pierwszej kolejności: {', '.join(urgent[:12])}. "
            "Dodatkowo sprawdź najlepsze okazje na moje stałe produkty: "
            f"{', '.join(secondary[:12])}."
        )
    elif urgent:
        items_part = (
            "PRIORYTET #1 — te produkty właśnie kończą się u mnie w domu i szukam na nie "
            f"najlepszych aktualnych lub nadchodzących (w ciągu 3 dni) promocji: "
            f"{', '.join(urgent[:15])}. Jeśli na część z nich nie ma promocji, dorzuć też "
            "2–3 naprawdę opłacalne hity z podstawowych kategorii w moich preferowanych sklepach."
        )
    elif secondary:
        items_part = (
            "Sprawdź najlepsze aktualne i nadchodzące (w ciągu 3 dni) promocje przede wszystkim "
            f"na moje stałe / kończące się produkty: {', '.join(secondary[:15])}. "
            "Jeśli na część z nich nie ma teraz promocji, wskaż też 2–3 naprawdę opłacalne "
            "hity z podstawowych kategorii spożywczych w moich preferowanych sklepach."
        )
    else:
        items_part = (
            "Nie mam jeszcze zapisanej listy stałych produktów ani paragonów — wybierz "
            "najlepsze, realnie opłacalne okazje z podstawowych kategorii codziennych "
            "(nabiał, pieczywo/masło, kawa, mięso/wędliny, owoce/warzywa, chemia domowa) "
            "w moich preferowanych (i nieomijanych) sklepach."
        )

    return (
        f"{stores_part}{items_part} "
        "Napisz krótko i konkretnie, do 1–2 sklepów najlepiej się wybrać i po jakie konkretnie "
        "produkty (z ceną, ceną za kg/l oraz warunkami promocji). "
        "Pomijaj pozorne promocje i sklepy z listy unikanych."
    )
