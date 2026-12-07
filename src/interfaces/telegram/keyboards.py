"""Typed inline keyboards and callback data factories for aiogram 3.x."""

import uuid
from typing import Literal

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


class ReceiptReviewCallback(CallbackData, prefix="rcpt"):
    action: Literal["confirm", "reject"]
    receipt_id: str


class ProfileActionCallback(CallbackData, prefix="prof"):
    action: Literal["refresh"]


class AdviceDetailsCallback(CallbackData, prefix="adv"):
    token: str
    mode: Literal["full", "short"]


class NotificationPrefCallback(CallbackData, prefix="notif"):
    action: Literal["enable", "disable"]


class StoreFormatCallback(CallbackData, prefix="sfmt"):
    store: str
    fmt: str


def receipt_review_keyboard(receipt_id: uuid.UUID) -> InlineKeyboardMarkup:
    """Human-in-the-loop buttons shown when a receipt still has a sum mismatch after Reflection."""
    rid = str(receipt_id)
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Zatwierdź mimo różnicy",
                    callback_data=ReceiptReviewCallback(action="confirm", receipt_id=rid).pack(),
                ),
                InlineKeyboardButton(
                    text="❌ Odrzuć paragon",
                    callback_data=ReceiptReviewCallback(action="reject", receipt_id=rid).pack(),
                ),
            ]
        ]
    )


def profile_keyboard() -> InlineKeyboardMarkup:
    """Inline action button displayed under `/profil`."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🔄 Odśwież profil z paragonów",
                    callback_data=ProfileActionCallback(action="refresh").pack(),
                )
            ]
        ]
    )


def advice_details_keyboard(token: str, *, expanded: bool = False) -> InlineKeyboardMarkup:
    """Toggle button between compact mobile summary and full store-grouped deal list."""
    if expanded:
        btn = InlineKeyboardButton(
            text="🔽 Zwiń szczegóły",
            callback_data=AdviceDetailsCallback(token=token, mode="short").pack(),
        )
    else:
        btn = InlineKeyboardButton(
            text="📋 Pokaż szczegóły i ceny",
            callback_data=AdviceDetailsCallback(token=token, mode="full").pack(),
        )
    return InlineKeyboardMarkup(inline_keyboard=[[btn]])


def notifications_keyboard(*, enabled: bool) -> InlineKeyboardMarkup:
    """Toggle button for proactive shopping briefings under `/powiadomienia`."""
    if enabled:
        btn = InlineKeyboardButton(
            text="🔕 Wyłącz piątkowy briefing",
            callback_data=NotificationPrefCallback(action="disable").pack(),
        )
    else:
        btn = InlineKeyboardButton(
            text="🔔 Włącz piątkowy briefing",
            callback_data=NotificationPrefCallback(action="enable").pack(),
        )
    return InlineKeyboardMarkup(inline_keyboard=[[btn]])


def store_format_keyboard(
    store_name: str,
    formats: tuple[str, ...],
) -> InlineKeyboardMarkup:
    """Inline buttons letting the user pick their preferred format for a multi-format chain."""
    row: list[InlineKeyboardButton] = [
        InlineKeyboardButton(
            text=fmt.replace("_", " ").title(),
            callback_data=StoreFormatCallback(store=store_name, fmt=fmt).pack(),
        )
        for fmt in formats
    ]
    all_btn = InlineKeyboardButton(
        text="Wszystkie / różne",
        callback_data=StoreFormatCallback(store=store_name, fmt="all").pack(),
    )
    return InlineKeyboardMarkup(inline_keyboard=[row, [all_btn]])
