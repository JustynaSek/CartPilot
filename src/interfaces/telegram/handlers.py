"""aiogram 3.x handlers — thin I/O layer delegating all logic to `src/services/`.

Zero SQL queries and zero LLM calls live here. Photos are downloaded strictly into RAM (`BytesIO`).
"""

import io
import logging
import uuid
from html import escape
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.enums import ChatAction
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import get_settings
from src.db.models import User
from src.domain.offer_utils import MULTI_FORMAT_STORES
from src.domain.schemas import ShoppingAdviceOutput
from src.interfaces.telegram.formatters import (
    format_cadence_report,
    format_email_settings,
    format_family_costs,
    format_flyer_result,
    format_ingestion_outcome,
    format_notifications_settings,
    format_profile,
    format_shopping_advice,
    format_shopping_advice_compact,
    format_staples_list,
    format_stats,
    format_store_format_prompt,
    format_store_format_saved,
    format_store_freshness,
)
from src.interfaces.telegram.keyboards import (
    AdviceDetailsCallback,
    EmailDigestPrefCallback,
    NotificationPrefCallback,
    ProfileActionCallback,
    ReceiptReviewCallback,
    StoreFormatCallback,
    advice_details_keyboard,
    notifications_keyboard,
    profile_keyboard,
    receipt_review_keyboard,
    store_format_keyboard,
)
from src.services.advisor_service import AdvisorService
from src.services.flyer_service import FlyerService
from src.services.ingestion_service import IngestionService
from src.services.profile_service import ProfileService, parse_staple_products
from src.services.telemetry import TRANSIENT_MODEL_ERRORS

logger = logging.getLogger(__name__)
router = Router(name="cartpilot")

# Bounded in-memory cache for expandable advice details (keyed by short token, user-scoped).
_ADVICE_CACHE: dict[str, tuple[uuid.UUID, ShoppingAdviceOutput]] = {}
_MAX_ADVICE_CACHE = 50


def _store_advice(user_id: uuid.UUID, advice: ShoppingAdviceOutput) -> str:
    if len(_ADVICE_CACHE) >= _MAX_ADVICE_CACHE:
        oldest_key = next(iter(_ADVICE_CACHE))
        _ADVICE_CACHE.pop(oldest_key, None)
    token = uuid.uuid4().hex[:10]
    _ADVICE_CACHE[token] = (user_id, advice)
    return token


async def _maybe_ask_store_formats(
    message: Message,
    session: AsyncSession,
    user_id: uuid.UUID,
    advice: ShoppingAdviceOutput,
) -> None:
    """Prompt the user for their preferred format when a multi-format chain appears."""
    mentioned = list(advice.recommended_stores) + [d.store_name for d in advice.matched_deals]
    unconfigured = await ProfileService(session).find_unconfigured_multi_format_stores(
        user_id, mentioned
    )
    for store in unconfigured[:1]:  # ask at most one store per turn to avoid clutter
        formats = MULTI_FORMAT_STORES.get(store)
        if formats:
            await message.answer(
                format_store_format_prompt(store),
                reply_markup=store_format_keyboard(store, formats),
            )


def _format_ai_error(exc: Exception) -> str:
    if isinstance(exc, TRANSIENT_MODEL_ERRORS):
        return (
            "⏳ <b>Serwery modelu AI są chwilowo przeciążone</b>\n"
            "Ponowiłam próbę automatycznie, ale nadal nie odpowiadają. "
            "Spróbuj ponownie za kilkanaście sekund!"
        )
    detail = escape(str(exc))[:300]
    return (
        "⚠️ <b>Błąd wywołania modelu AI</b>\n"
        f"<code>{escape(type(exc).__name__)}: {detail}</code>\n\n"
        "Sprawdź nazwę modelu i klucz API w pliku <code>.env</code> oraz logi w terminalu."
    )


@router.message(CommandStart())
async def handle_start(message: Message, session: AsyncSession) -> None:
    if message.from_user is None:
        return
    display_name = message.from_user.full_name or message.from_user.username or "Użytkownik"
    user, _ = await ProfileService(session).register_telegram_user(
        telegram_id=message.from_user.id,
        display_name=display_name,
    )
    if user.is_active:
        await message.answer(
            f"👋 Cześć, <b>{display_name}</b>! Konto CartPilot jest aktywne.\n\n"
            "Wyślij zdjęcie paragonu lub lodówki, albo użyj komend:\n"
            "• /gdzie_kupic — doradca zakupowy na bazie gazetek i Twojej historii\n"
            "• /stale — lista stałych produktów do śledzenia w promocjach\n"
            "• /email — mail z podsumowaniem po pojawieniu się nowych gazetek\n"
            "• /co_kupuje — co się kończy i najczęstsze zakupy\n"
            "• /profil — Twój profil zakupowy\n"
            "• /statystyki — wydatki z ostatnich 30 dni\n"
            "• /powiadomienia — briefing i powiadomienia e-mail\n\n"
            "Możesz też napisać zwykłą wiadomość, np. <i>„kończy mi się czekolada, gdzie dziś "
            "pojechać?”</i> albo <i>„unikam Biedronki”</i>."
        )
    else:
        await message.answer(
            f"👋 Cześć! Zarejestrowałam Twoje konto, ale czeka jeszcze na aktywację.\n"
            f"Twoje Telegram ID: <code>{message.from_user.id}</code>\n"
            "Dodaj je do <code>ADMIN_TELEGRAM_IDS</code> w <code>.env</code> lub poproś admina."
        )


@router.message(F.photo)
async def handle_photo(
    message: Message,
    bot: Bot,
    session: AsyncSession,
    current_user: User,
) -> None:
    if not message.photo:
        return

    await bot.send_chat_action(chat_id=message.chat.id, action=ChatAction.TYPING)
    status_msg = await message.answer("🔍 Analizuję zdjęcie...")

    # Download highest-resolution photo strictly into RAM (never persisted to disk).
    buffer = io.BytesIO()
    await bot.download(message.photo[-1], destination=buffer)
    image_bytes = buffer.getvalue()

    try:
        outcome = await IngestionService(session).process_photo(current_user, image_bytes)
        if outcome.status == "receipt_confirmed":
            await ProfileService(session).maybe_auto_refresh_profile(current_user.id)
    except Exception as exc:
        logger.exception("Photo ingestion failed for user %s", current_user.id)
        await status_msg.edit_text(_format_ai_error(exc))
        return

    reply_text = format_ingestion_outcome(outcome)
    keyboard = (
        receipt_review_keyboard(outcome.receipt_id)
        if outcome.status == "receipt_pending_review" and outcome.receipt_id is not None
        else None
    )
    await status_msg.edit_text(reply_text, reply_markup=keyboard)


@router.message(F.document)
async def handle_flyer_pdf(
    message: Message,
    bot: Bot,
    session: AsyncSession,
    current_user: User,
) -> None:
    doc = message.document
    if doc is None:
        return
    is_pdf = (doc.mime_type == "application/pdf") or (
        bool(doc.file_name) and doc.file_name.lower().endswith(".pdf")
    )
    if not is_pdf:
        await message.answer("📎 Obsługuję wyłącznie zdjęcia oraz pliki PDF z gazetkami.")
        return

    if current_user.telegram_id not in get_settings().admin_telegram_ids:
        await message.answer("🔒 Wgrywanie gazetek promocyjnych jest dostępne tylko dla admina.")
        return

    store_name = (message.caption or "").strip()
    if not store_name:
        store_name = Path(doc.file_name or "inne").stem

    await bot.send_chat_action(chat_id=message.chat.id, action=ChatAction.TYPING)
    status_msg = await message.answer(
        f"🗞️ Analizuję gazetkę PDF (<b>{escape(store_name)}</b>)... To może potrwać chwilę."
    )

    buffer = io.BytesIO()
    await bot.download(doc, destination=buffer)
    pdf_bytes = buffer.getvalue()

    try:
        result = await FlyerService(session).ingest_pdf(
            pdf_bytes=pdf_bytes,
            store_name=store_name,
            user_id=current_user.id,
            trigger_type="telegram_flyer",
        )
    except Exception as exc:
        logger.exception("Flyer PDF ingestion failed for store %s", store_name)
        await status_msg.edit_text(_format_ai_error(exc))
        return

    await status_msg.edit_text(format_flyer_result(result))


@router.message(Command("gdzie_kupic"))
async def handle_gdzie_kupic(
    message: Message,
    bot: Bot,
    session: AsyncSession,
    current_user: User,
) -> None:
    raw = (message.text or "").removeprefix("/gdzie_kupic").strip()
    question = (
        raw
        if raw
        else "Co dzisiaj warto kupić i do którego sklepu najlepiej pojechać na podstawie "
        "moich kończących się produktów i aktualnych promocji?"
    )
    await bot.send_chat_action(chat_id=message.chat.id, action=ChatAction.TYPING)
    status_msg = await message.answer("🧭 Sprawdzam promocje, Twój profil i historię zakupów...")
    try:
        advice = await AdvisorService(session).get_advice(current_user.id, question)
    except Exception as exc:
        logger.exception("Advisor failed for user %s", current_user.id)
        await status_msg.edit_text(_format_ai_error(exc))
        return
    token = _store_advice(current_user.id, advice)
    keyboard = advice_details_keyboard(token, expanded=False) if advice.matched_deals else None
    await status_msg.edit_text(format_shopping_advice_compact(advice), reply_markup=keyboard)
    await _maybe_ask_store_formats(message, session, current_user.id, advice)


@router.message(Command("co_kupuje"))
async def handle_co_kupuje(
    message: Message,
    session: AsyncSession,
    current_user: User,
) -> None:
    report = await ProfileService(session).get_cadence_report(current_user.id)
    await message.answer(format_cadence_report(report))


@router.message(Command("profil"))
async def handle_profil(
    message: Message,
    session: AsyncSession,
    current_user: User,
) -> None:
    profile = await ProfileService(session).get_profile(current_user.id)
    await message.answer(format_profile(profile), reply_markup=profile_keyboard())


@router.message(Command("statystyki"))
async def handle_statystyki(
    message: Message,
    session: AsyncSession,
    current_user: User,
) -> None:
    report = await ProfileService(session).get_stats(current_user.id, days=30)
    await message.answer(format_stats(report))


@router.message(Command("gazetki"))
async def handle_gazetki(
    message: Message,
    session: AsyncSession,
    current_user: User,
) -> None:
    owner_id = get_settings().effective_owner_telegram_id
    if owner_id is None or message.from_user is None or message.from_user.id != owner_id:
        await message.answer("🔒 Ta komenda jest dostępna tylko dla właściciela bota.")
        return
    freshness = await FlyerService(session).get_store_freshness()
    await message.answer(format_store_freshness(freshness))


@router.message(Command("koszty"))
async def handle_koszty(
    message: Message,
    session: AsyncSession,
    current_user: User,
) -> None:
    owner_id = get_settings().effective_owner_telegram_id
    if owner_id is None or message.from_user is None or message.from_user.id != owner_id:
        await message.answer("🔒 Ta komenda jest dostępna tylko dla właściciela bota.")
        return
    rows = await ProfileService(session).get_family_cost_breakdown(days=30)
    await message.answer(format_family_costs(rows, days=30))


@router.message(Command("email"))
async def handle_email(
    message: Message,
    session: AsyncSession,
    current_user: User,
) -> None:
    raw = (message.text or "").removeprefix("/email").strip()
    profile_service = ProfileService(session)
    if not raw:
        email, enabled = await profile_service.get_email_settings(current_user.id)
        await message.answer(format_email_settings(email, enabled=enabled))
        return

    try:
        saved_email, enabled = await profile_service.set_email_address(
            current_user.id, raw, auto_enable=True
        )
    except ValueError as exc:
        await message.answer(f"⚠️ {escape(str(exc))}")
        return

    await message.answer(
        f"✅ Zapisano adres <code>{escape(saved_email)}</code> "
        "i włączono maile po nowych gazetkach!\n\n"
        "<i>Możesz też dodać swoje stałe zakupy komendą <code>/stale masło, kawa, mleko</code>, "
        "żeby maile były maksymalnie trafne.</i>"
        if enabled
        else format_email_settings(saved_email, enabled=enabled)
    )


@router.message(Command("stale"))
async def handle_stale(
    message: Message,
    session: AsyncSession,
    current_user: User,
) -> None:
    raw = (message.text or "").removeprefix("/stale").strip()
    profile_service = ProfileService(session)
    if not raw:
        profile = await profile_service.get_profile(current_user.id)
        await message.answer(format_staples_list(profile.staple_products, saved=False))
        return

    if raw.lower() in {"wyczysc", "wyczyść", "clear"}:
        updated = await profile_service.set_staple_products(current_user.id, [])
        await message.answer(format_staples_list(updated.staple_products, saved=True))
        return

    parsed = parse_staple_products(raw)
    updated = await profile_service.set_staple_products(current_user.id, parsed)
    await message.answer(format_staples_list(updated.staple_products, saved=True))


@router.message(Command("powiadomienia"))
async def handle_powiadomienia(
    message: Message,
    session: AsyncSession,
    current_user: User,
) -> None:
    profile_service = ProfileService(session)
    enabled = await profile_service.is_briefing_enabled(current_user.id)
    email, email_enabled = await profile_service.get_email_settings(current_user.id)
    await message.answer(
        format_notifications_settings(
            enabled=enabled,
            email=email,
            email_digest_enabled=email_enabled,
        ),
        reply_markup=notifications_keyboard(
            enabled=enabled,
            email_digest_enabled=email_enabled if email else None,
        ),
    )


@router.callback_query(NotificationPrefCallback.filter())
async def handle_notification_pref_callback(
    callback: CallbackQuery,
    callback_data: NotificationPrefCallback,
    session: AsyncSession,
    current_user: User,
) -> None:
    profile_service = ProfileService(session)
    want_enabled = callback_data.action == "enable"
    enabled = await profile_service.set_briefing_enabled(current_user.id, want_enabled)
    email, email_enabled = await profile_service.get_email_settings(current_user.id)
    if isinstance(callback.message, Message):
        await callback.message.edit_text(
            format_notifications_settings(
                enabled=enabled,
                email=email,
                email_digest_enabled=email_enabled,
            ),
            reply_markup=notifications_keyboard(
                enabled=enabled,
                email_digest_enabled=email_enabled if email else None,
            ),
        )
    await callback.answer(
        "🔔 Briefing włączony!" if enabled else "🔕 Briefing wyłączony."
    )


@router.callback_query(EmailDigestPrefCallback.filter())
async def handle_email_digest_pref_callback(
    callback: CallbackQuery,
    callback_data: EmailDigestPrefCallback,
    session: AsyncSession,
    current_user: User,
) -> None:
    profile_service = ProfileService(session)
    email, _ = await profile_service.get_email_settings(current_user.id)
    if not email:
        await callback.answer("Najpierw ustaw adres przez /email", show_alert=True)
        return
    want_enabled = callback_data.action == "enable"
    email_enabled = await profile_service.set_email_digest_enabled(current_user.id, want_enabled)
    briefing_enabled = await profile_service.is_briefing_enabled(current_user.id)
    if isinstance(callback.message, Message):
        await callback.message.edit_text(
            format_notifications_settings(
                enabled=briefing_enabled,
                email=email,
                email_digest_enabled=email_enabled,
            ),
            reply_markup=notifications_keyboard(
                enabled=briefing_enabled,
                email_digest_enabled=email_enabled,
            ),
        )
    await callback.answer(
        "📧 Maile po gazetkach włączone!" if email_enabled else "📭 Maile po gazetkach wyłączone."
    )


@router.callback_query(StoreFormatCallback.filter())
async def handle_store_format_callback(
    callback: CallbackQuery,
    callback_data: StoreFormatCallback,
    session: AsyncSession,
    current_user: User,
) -> None:
    await ProfileService(session).set_store_format_preference(
        current_user.id,
        callback_data.store,
        callback_data.fmt,
    )
    confirmation = format_store_format_saved(callback_data.store, callback_data.fmt)
    if isinstance(callback.message, Message):
        await callback.message.edit_text(confirmation, reply_markup=None)
    await callback.answer("✅ Zapisano w Twoim profilu!")


@router.callback_query(ReceiptReviewCallback.filter())
async def handle_receipt_review_callback(
    callback: CallbackQuery,
    callback_data: ReceiptReviewCallback,
    session: AsyncSession,
    current_user: User,
) -> None:
    receipt_id = uuid.UUID(callback_data.receipt_id)
    new_status = "confirmed" if callback_data.action == "confirm" else "rejected"
    profile_service = ProfileService(session)
    updated = await profile_service.set_receipt_status(current_user.id, receipt_id, new_status)

    if not updated:
        await callback.answer("Nie znaleziono paragonu.", show_alert=True)
        return

    if new_status == "confirmed":
        await profile_service.maybe_auto_refresh_profile(current_user.id)
        label = "✅ Paragon został zatwierdzony."
    else:
        label = "❌ Paragon został odrzucony."

    await callback.answer(label)
    if isinstance(callback.message, Message):
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.message.answer(label)


@router.callback_query(ProfileActionCallback.filter(F.action == "refresh"))
async def handle_profile_refresh_callback(
    callback: CallbackQuery,
    session: AsyncSession,
    current_user: User,
) -> None:
    await callback.answer("Odświeżam profil na podstawie paragonów...")
    try:
        updated = await ProfileService(session).refresh_profile(current_user.id)
    except Exception as exc:
        logger.exception("Profile refresh failed for user %s", current_user.id)
        if isinstance(callback.message, Message):
            await callback.message.answer(_format_ai_error(exc))
        return
    if isinstance(callback.message, Message):
        await callback.message.edit_text(
            format_profile(updated, header="👤 Profil odświeżony z paragonów"),
            reply_markup=profile_keyboard(),
        )


@router.callback_query(AdviceDetailsCallback.filter())
async def handle_advice_details_callback(
    callback: CallbackQuery,
    callback_data: AdviceDetailsCallback,
    current_user: User,
) -> None:
    cached = _ADVICE_CACHE.get(callback_data.token)
    if cached is None or cached[0] != current_user.id:
        await callback.answer(
            "Szczegóły wygasły po restarcie bota — zadaj pytanie ponownie.",
            show_alert=True,
        )
        return

    _, advice = cached
    expanded = callback_data.mode == "full"
    text = format_shopping_advice(advice) if expanded else format_shopping_advice_compact(advice)
    await callback.answer()
    if isinstance(callback.message, Message):
        await callback.message.edit_text(
            text,
            reply_markup=advice_details_keyboard(callback_data.token, expanded=expanded),
        )


@router.message(F.text & ~F.text.startswith("/"))
async def handle_plain_text(
    message: Message,
    bot: Bot,
    session: AsyncSession,
    current_user: User,
) -> None:
    if not message.text:
        return
    await bot.send_chat_action(chat_id=message.chat.id, action=ChatAction.TYPING)
    advisor_service = AdvisorService(session)
    try:
        routed = await advisor_service.classify_intent(current_user.id, message.text)
        if routed.intent == "advice":
            advice = await advisor_service.get_advice(current_user.id, message.text)
            token = _store_advice(current_user.id, advice)
            keyboard = (
                advice_details_keyboard(token, expanded=False) if advice.matched_deals else None
            )
            await message.answer(format_shopping_advice_compact(advice), reply_markup=keyboard)
            await _maybe_ask_store_formats(message, session, current_user.id, advice)
            return

        updated = await ProfileService(session).update_profile_from_chat(
            current_user.id,
            message.text,
        )
    except Exception as exc:
        logger.exception("Chat handling failed for user %s", current_user.id)
        await message.answer(_format_ai_error(exc))
        return
    await message.answer(
        format_profile(updated, header="✅ Zapamiętałam Twoje preferencje"),
        reply_markup=profile_keyboard(),
    )
