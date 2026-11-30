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
