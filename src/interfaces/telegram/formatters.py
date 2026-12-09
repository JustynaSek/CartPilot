"""Pure Polish UX message formatters (HTML parse mode, escaped safely)."""

import re
from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from html import escape

from src.db.repositories.agent_run_repo import UserCostRow
from src.db.repositories.offer_repo import StoreFreshness
from src.domain.offer_utils import format_store_label
from src.domain.schemas import (
    MatchedDeal,
    ReceiptItemExtraction,
    ShoppingAdviceOutput,
    UserProfileOutput,
)
from src.services.flyer_service import FlyerPersistResult
from src.services.ingestion_service import IngestionOutcome
from src.services.profile_service import CadenceReport, StatsReport

_MAX_PREVIEW_ITEMS = 25

_LEVEL_EMOJI = {
    "high": "🟢",
    "medium": "🟡",
    "low": "🟠",
    "empty": "🔴",
}

_SOURCE_LABEL = {
    "fridge": "Lodówka",
    "pantry": "Szafka / spiżarnia",
    "groceries": "Zakupy",
}


def _format_receipt_items(items: list[ReceiptItemExtraction]) -> str:
    """Format a compact list of extracted receipt items (capped for Telegram's 4096 char limit)."""
    if not items:
        return ""

    lines = ["\n📋 <b>Odczytane pozycje:</b>"]
    for item in items[:_MAX_PREVIEW_ITEMS]:
        name = escape(item.normalized_name)
        qty_part = ""
        if item.unit != "szt" or item.quantity != Decimal("1"):
            qty_str = f"{item.quantity.normalize():f}"
            qty_part = f" ({qty_str} {escape(item.unit)})"
        discount_part = (
            f" <i>(rabat -{item.discount_amount:.2f})</i>"
            if item.discount_amount > Decimal("0")
            else ""
        )
        lines.append(f"• {name}{qty_part} — <b>{item.total_price:.2f} PLN</b>{discount_part}")

    hidden = len(items) - _MAX_PREVIEW_ITEMS
    if hidden > 0:
        lines.append(f"<i>… i jeszcze {hidden} pozycji.</i>")
    return "\n".join(lines)


def format_ingestion_outcome(outcome: IngestionOutcome) -> str:
    """Format the result of `IngestionService.process_photo` for Telegram HTML."""
    if outcome.status == "daily_limit_exceeded":
        return (
            f"⏳ Osiągnięto dzienny limit zdjęć ({outcome.daily_used}/{outcome.daily_limit}).\n"
            "Spróbuj ponownie jutro!"
        )

    if outcome.status == "unsupported":
        reason = escape(outcome.classification.reason) if outcome.classification else "nieznany typ"
        return f"🤔 To zdjęcie nie wygląda na paragon ani zapasy spożywcze.\n<i>Powód: {reason}</i>"

    if outcome.status == "pantry_saved" and outcome.pantry is not None:
        pantry = outcome.pantry
        header = _SOURCE_LABEL.get(pantry.source_type, pantry.source_type)
        lines = [f"🧊 <b>{header} — zapisano migawkę</b>"]
        if pantry.items:
            for item in pantry.items[:25]:
                icon = _LEVEL_EMOJI.get(item.level, "•")
                lines.append(f"{icon} {escape(item.name)} ({escape(item.level)})")
        else:
            lines.append("Nie wykryto konkretnych produktów.")
        if pantry.summary_note:
            lines.append(f"\n📝 <i>{escape(pantry.summary_note)}</i>")
        return "\n".join(lines)

    if outcome.receipt is not None and outcome.validation is not None:
        rec = outcome.receipt
        val = outcome.validation
        store = escape(rec.store_name or "Nieznany sklep")
        date_str = rec.purchased_at.strftime("%Y-%m-%d %H:%M") if rec.purchased_at else "brak daty"
        total_str = f"{rec.total_amount:.2f} PLN" if rec.total_amount is not None else "brak"
        items_count = len(rec.items)

        items_block = _format_receipt_items(rec.items)

        if outcome.status == "receipt_confirmed":
            badge = "✅ <b>Paragon zapisany</b>"
            if outcome.reflection_used:
                badge += " <i>(poprawiony w kroku refleksji)</i>"
            return (
                f"{badge}\n"
                f"🏪 Sklep: <b>{store}</b>\n"
                f"📅 Data: {date_str}\n"
                f"🧾 Pozycje: {items_count} | Suma: <b>{total_str}</b>"
                f"{items_block}"
            )

        reason = escape(val.reflection_feedback or "Rozbieżność sumy na paragonie.")
        return (
            "⚠️ <b>Paragon wymaga potwierdzenia</b>\n"
            f"🏪 Sklep: <b>{store}</b>\n"
            f"📅 Data: {date_str}\n"
            f"🧾 Pozycje: {items_count} | Suma pozycji: <b>{val.computed_sum:.2f} PLN</b> "
            f"| SUMA PLN: <b>{total_str}</b>"
            f"{items_block}\n\n"
            f"<i>{reason}</i>\n"
            "Co zrobić z tym paragonem?"
        )

    return "✅ Przetworzono zdjęcie."


def format_cadence_report(report: CadenceReport) -> str:
    """Format `/co_kupuje` output: restock candidates + top 10 recurring products."""
    if not report.top_items and not report.restock_candidates:
        return (
            "📊 Za mało danych do wyliczenia cykli zakupowych.\n"
            "Wyślij min. 2 paragony z różnych dni zawierające te same produkty!"
        )

    lines: list[str] = []
    if report.restock_candidates:
        lines.append("🛒 <b>Prawdopodobnie kończą się (czas uzupełnić):</b>")
        for item in report.restock_candidates[:10]:
            lines.append(
                f"• <b>{escape(item.normalized_name)}</b> — co ~{item.avg_interval_days:.1f} dni "
                f"(ostatnio {item.days_since_last:.1f} dni temu)"
            )
    else:
        lines.append("✨ Wygląda na to, że żaden z regularnych produktów jeszcze się nie kończy.")

    if report.top_items:
        lines.append("\n🔁 <b>Najczęściej kupowane (top 10):</b>")
        for item in report.top_items:
            lines.append(
                f"• {escape(item.normalized_name)} — {item.purchase_count}x "
                f"(co ~{item.avg_interval_days:.1f} dni)"
            )

    return "\n".join(lines)


def format_profile(profile: UserProfileOutput, *, header: str = "👤 Twój profil zakupowy") -> str:
    """Format `/profil` or chat preference confirmation message."""
    lines = [f"<b>{escape(header)}</b>\n"]
    if profile.profile_markdown:
        lines.append(escape(profile.profile_markdown))
    else:
        lines.append(
            "<i>Profil jest jeszcze pusty. Wyślij kilka paragonów lub napisz mi swoje "
            "preferencje (np. „kupuję głównie w Lidlu, unikam Biedronki”).</i>"
        )

    pref = ", ".join(escape(s) for s in profile.preferred_stores) or "brak"
    avoid = ", ".join(escape(s) for s in profile.avoided_stores) or "brak"
    lines.append(f"\n✅ <b>Preferowane sklepy:</b> {pref}")
    lines.append(f"⛔ <b>Omijane sklepy:</b> {avoid}")

    if profile.staple_products:
        staples = ", ".join(escape(item) for item in profile.staple_products)
        lines.append(f"🧺 <b>Stałe produkty:</b> {staples}")
    else:
        lines.append("🧺 <b>Stałe produkty:</b> <i>brak (dodaj przez /stale)</i>")

    if profile.custom_rules:
        rules = "\n".join(f"• {escape(r)}" for r in profile.custom_rules)
        lines.append(f"\n📌 <b>Twoje zasady:</b>\n{rules}")

    return "\n".join(lines)


def format_stats(report: StatsReport) -> str:
    """Format `/statystyki` 30-day summary + estimated API spend."""
    lines = [
        f"📈 <b>Statystyki (ostatnie {report.days} dni)</b>",
        f"💰 Łączne wydatki: <b>{report.total_spend_pln:.2f} PLN</b>",
    ]

    if report.stores:
        lines.append("\n🏪 <b>Sklepy:</b>")
        for st in report.stores:
            lines.append(f"• {escape(st.store)} — {st.total_pln:.2f} PLN ({st.visits} wizyt)")

    if report.categories:
        lines.append("\n📦 <b>Top kategorie:</b>")
        for cat in report.categories:
            lines.append(f"• {escape(cat.category)} — {cat.total_pln:.2f} PLN")

    lines.append(f"\n🤖 Szacowany koszt API: <code>${report.api_cost_usd:.4f}</code>")
    return "\n".join(lines)


def format_flyer_result(result: FlyerPersistResult) -> str:
    """Format PDF flyer ingestion summary for admin Telegram feedback."""
    dates = (
        f"{result.valid_from.isoformat()} – {result.valid_to.isoformat()}"
        if result.valid_from and result.valid_to
        else "brak dat"
    )
    return (
        "🗞️ <b>Gazetka przetworzona</b>\n"
        f"🏪 Sklep: <b>{escape(result.store_name)}</b>\n"
        f"📅 Ważność: {dates}\n"
        f"📄 Strony: {result.pages_processed} "
        f"(pominięte niespożywcze: {result.pages_skipped_non_grocery})\n"
        f"🏷️ Zapisano promocji: <b>{result.offers_saved}</b>"
    )


_MD_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")


def _safe_tg_bold(text: str) -> str:
    """Escape HTML and convert `**bold**` markers to Telegram `<b>` tags safely."""
    return _MD_BOLD_RE.sub(r"<b>\1</b>", escape(text))


def format_shopping_advice_compact(advice: ShoppingAdviceOutput) -> str:
    """Short mobile-first summary shown by default (fits on 1 phone screen)."""
    lines = ["🧭 <b>Plan zakupów</b>\n", _safe_tg_bold(advice.summary_text)]

    if advice.highlights:
        lines.append("")
        for hl in advice.highlights[:6]:
            if hl.strip():
                lines.append(f"• {_safe_tg_bold(hl.strip())}")

    if advice.recommended_stores:
        stores = ", ".join(escape(s.replace("_", " ").title()) for s in advice.recommended_stores)
        lines.append(f"\n🏪 <b>Sklepy:</b> {stores}")

    if advice.avoided_store_note:
        tip_lines = "\n".join(
            f"• {_safe_tg_bold(line.strip())}"
            for line in advice.avoided_store_note.splitlines()
            if line.strip()
        )
        lines.append(f"\n💡 <b>Warto wiedzieć:</b>\n{tip_lines}")

    return "\n".join(lines)


def format_shopping_advice(
    advice: ShoppingAdviceOutput,
    *,
    today: date | None = None,
) -> str:
    """Format Shopping Advisor recommendations grouped by store for crisp Telegram readability."""
    ref_day = today or date.today()
    lines = ["🧭 <b>Plan zakupów</b>\n", _safe_tg_bold(advice.summary_text)]

    if advice.highlights:
        lines.append("")
        for hl in advice.highlights[:6]:
            if hl.strip():
                lines.append(f"• {_safe_tg_bold(hl.strip())}")

    if advice.matched_deals:
        by_store: dict[tuple[str, str], list[MatchedDeal]] = defaultdict(list)
        for deal in advice.matched_deals[:14]:
            by_store[(deal.store_name, deal.store_format)].append(deal)

        for (store, fmt), deals in by_store.items():
            store_title = escape(format_store_label(store, fmt).upper())
            lines.append(f"\n🏪 <b>{store_title}</b>")
            for deal in deals:
                is_upcoming = deal.valid_from is not None and deal.valid_from > ref_day
                prefix = "⏳ " if is_upcoming else "• "
                price_bits: list[str] = []
                if deal.promo_price is not None:
                    price_bits.append(f"<b>{deal.promo_price:.2f} zł</b>")
                if deal.unit_price_text:
                    price_bits.append(f"<i>({escape(deal.unit_price_text)})</i>")

                date_part = ""
                if is_upcoming and deal.valid_from is not None:
                    date_part = f" [od {deal.valid_from.strftime('%d.%m')}]"
                elif deal.valid_to is not None:
                    date_part = f" [do {deal.valid_to.strftime('%d.%m')}]"

                price_str = f" — {' '.join(price_bits)}" if price_bits else ""
                lines.append(f"{prefix}{escape(deal.product_name)}{price_str}{date_part}")

                if deal.conditions:
                    lines.append(f"   ↳ <i>{escape(deal.conditions)}</i>")
                if deal.comparison_note:
                    lines.append(f"   ↳ {escape(deal.comparison_note)}")
    elif advice.recommended_stores:
        stores = ", ".join(escape(s.replace("_", " ")) for s in advice.recommended_stores)
        lines.append(f"\n🏪 <b>Polecane sklepy:</b> {stores}")

    if advice.avoided_store_note:
        tip_lines = "\n".join(
            f"• {_safe_tg_bold(line.strip())}"
            for line in advice.avoided_store_note.splitlines()
            if line.strip()
        )
        lines.append(f"\n💡 <b>Warto wiedzieć:</b>\n{tip_lines}")

    return "\n".join(lines)


def format_store_freshness(freshness: Sequence[StoreFreshness]) -> str:
    """Format `/gazetki` owner status report across all monitored supermarket chains."""
    lines = ["📰 <b>Status gazetek promocyjnych</b>", ""]
    stale_count = 0
    for row in freshness:
        label = escape(row.store_name.replace("_", " ").title())
        if row.is_stale:
            stale_count += 1
            lines.append(f"⚠️ <b>{label}</b> — brak aktywnych ofert")
        else:
            until = (
                f" (do {row.latest_valid_to.strftime('%d.%m.%Y')})"
                if row.latest_valid_to
                else ""
            )
            lines.append(f"✅ <b>{label}</b> — {row.active_offers} ofert{until}")

    lines.append("")
    if stale_count == 0:
        lines.append("Wszystkie monitorowane sieci mają aktualne gazetki.")
    else:
        lines.append(f"⚠️ Sklepy wymagające aktualizacji: <b>{stale_count}</b>.")
    return "\n".join(lines)


def format_notifications_settings(
    *,
    enabled: bool,
    email: str | None = None,
    email_digest_enabled: bool = False,
) -> str:
    """Format `/powiadomienia` status screen for Telegram briefings and post-flyer emails."""
    tg_status = "🔔 <b>Włączone</b>" if enabled else "🔕 <b>Wyłączone</b>"
    if email:
        mail_status = (
            f"📧 <b>Włączone</b> (<code>{escape(email)}</code>)"
            if email_digest_enabled
            else f"📭 <b>Wyłączone</b> (<code>{escape(email)}</code>)"
        )
    else:
        mail_status = "📭 <b>Brak adresu</b> — ustaw przez <code>/email twoj@adres.pl</code>"

    return (
        "⚙️ <b>Powiadomienia zakupowe</b>\n\n"
        f"• Piątkowy briefing (Telegram): {tg_status}\n"
        f"• Mail po nowych gazetkach: {mail_status}\n\n"
        "Gdy mail jest włączony, po pojawieniu się nowych gazetek dostaniesz krótkie "
        "podsumowanie, dokąd i po co opłaca się pojechać (na bazie Twoich stałych "
        "produktów z <code>/stale</code>, profilu i paragonów)."
    )


def format_email_settings(email: str | None, *, enabled: bool) -> str:
    """Format `/email` status and usage instructions."""
    if not email:
        return (
            "📧 <b>Powiadomienia e-mail po nowych gazetkach</b>\n\n"
            "Nie masz jeszcze zapisanego adresu e-mail.\n"
            "Ustaw go komendą:\n"
            "<code>/email twoj.adres@gmail.com</code>"
        )
    status = "✅ włączone" if enabled else "🔕 wyłączone (włącz w /powiadomienia)"
    return (
        "📧 <b>Twój adres e-mail:</b> "
        f"<code>{escape(email)}</code>\n"
        f"Status maili po nowych gazetkach: <b>{status}</b>\n\n"
        "Aby zmienić adres, wpisz np. <code>/email nowy@adres.pl</code>."
    )


def format_staples_list(items: Sequence[str], *, saved: bool = False) -> str:
    """Format `/stale` current list or confirmation after saving."""
    if not items:
        prefix = "✅ Wyczyszczono listę stałych produktów.\n\n" if saved else ""
        return (
            f"{prefix}🧺 <b>Twoje stałe produkty</b> — lista jest pusta.\n\n"
            "Wpisz po przecinku rzeczy, które kupujesz regularnie, np.:\n"
            "<code>/stale masło, mleko bez laktozy, kawa ziarnista, filet z kurczaka</code>\n\n"
            "Dzięki temu CartPilot wyśle trafnego maila po nowych gazetkach nawet bez paragonów!"
        )
    header = "✅ <b>Zapisano stałe produkty</b>" if saved else "🧺 <b>Twoje stałe produkty</b>"
    bullets = "\n".join(f"• {escape(item)}" for item in items)
    return (
        f"{header} ({len(items)}):\n\n{bullets}\n\n"
        "<i>Aby podmienić listę, wyślij ponownie <code>/stale ...</code> "
        "(lub <code>/stale wyczysc</code>).</i>"
    )


def format_proactive_briefing(
    advice: ShoppingAdviceOutput,
    restock_items: Sequence[str],
    *,
    today: date | None = None,
) -> str:
    """Format a proactive Friday briefing message combining restock signals and matched deals."""
    tracked = ", ".join(escape(item) for item in restock_items[:8])
    body = format_shopping_advice(advice, today=today)
    return (
        "🔔 <b>Twój briefing zakupowy</b>\n"
        f"<i>Sprawdziłam promocje na kończące się produkty: {tracked}</i>\n\n"
        f"{body}\n\n"
        "<i>Możesz wyłączyć te przypomnienia w dowolnej chwili komendą /powiadomienia.</i>"
    )


def _format_tokens(count: int) -> str:
    """Format token count compactly for mobile Telegram (e.g. 850, 2.0k, 142k, 1.25M)."""
    if count >= 1_000_000:
        return f"{count / 1_000_000:.2f}M"
    if count >= 10_000:
        return f"{round(count / 1_000)}k"
    if count >= 1_000:
        return f"{count / 1_000:.1f}k"
    return str(count)


def format_family_costs(
    rows: Sequence[UserCostRow],
    *,
    days: int = 30,
    usd_to_pln: Decimal = Decimal("4.00"),
) -> str:
    """Format owner-only `/koszty` API spend and token breakdown per user and background jobs."""
    lines = [f"💸 <b>Koszty AI (ostatnie {days} dni)</b>", ""]
    if not rows:
        lines.append("Brak zarejestrowanych wywołań AI w tym okresie.")
        return "\n".join(lines)

    total_usd = Decimal("0")
    total_calls = 0
    total_tokens_in = 0
    total_tokens_out = 0
    for row in rows:
        total_usd += row.cost_usd
        total_calls += row.calls
        total_tokens_in += row.tokens_in
        total_tokens_out += row.tokens_out
        pln = row.cost_usd * usd_to_pln
        lines.append(
            f"• <b>{escape(row.label)}</b> — <b>~{pln:.2f} zł</b> "
            f"(<code>${row.cost_usd:.4f}</code>, {row.calls} wywołań)"
        )
        lines.append(
            f"   ↳ tokeny: <code>{_format_tokens(row.tokens_in)} in / "
            f"{_format_tokens(row.tokens_out)} out</code>"
        )

    total_pln = total_usd * usd_to_pln
    lines.extend(
        [
            "",
            f"📊 <b>Razem:</b> ~<b>{total_pln:.2f} zł</b> "
            f"(<code>${total_usd:.4f}</code>, {total_calls} wywołań)",
            f"🔢 <b>Tokeny razem:</b> <code>{_format_tokens(total_tokens_in)} in / "
            f"{_format_tokens(total_tokens_out)} out</code>",
            "<i>Przelicznik orientacyjny: 1 USD ≈ 4,00 PLN.</i>",
        ]
    )
    return "\n".join(lines)


def format_store_format_prompt(store_name: str) -> str:
    """Short follow-up asking which physical format of a multi-format chain the user visits."""
    label = escape(format_store_label(store_name))
    return (
        f"🏪 Widzę oferty z sieci <b>{label}</b> — różne formaty tej sieci mają osobne gazetki.\n"
        f"Do którego formatu <b>{label}</b> zwykle jeździsz? "
        "Zapiszę to w Twoim profilu, żebym nie polecała promocji z innego sklepu."
    )


def format_store_format_saved(store_name: str, store_format: str) -> str:
    """Clear confirmation after saving the user's preferred store format to their profile."""
    label = escape(format_store_label(store_name))
    if store_format == "all":
        choice = "wszystkie formaty"
    else:
        choice = f"format <b>{escape(store_format.replace('_', ' ').title())}</b>"
    return (
        f"✅ <b>Zapisałam w Twoim profilu:</b> {label} → {choice}.\n"
        "Od teraz będę dopasowywać promocje do tego wyboru "
        "(możesz to zmienić w każdej chwili na czacie lub w /profil)."
    )
