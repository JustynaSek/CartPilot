"""Pydantic v2 request and response schemas for the CartPilot REST API."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from src.domain.schemas import CadenceItem, PantryItem, PantrySourceType


class RequestCodeBody(BaseModel):
    email: str = Field(min_length=3, max_length=255)


class RequestCodeResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    message: str
    expires_at: datetime


class VerifyCodeBody(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    code: str = Field(min_length=6, max_length=12)


class AuthSessionResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user_id: uuid.UUID
    email: str
    display_name: str


class CurrentUserResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: uuid.UUID
    email: str | None
    display_name: str
    email_digest_enabled: bool
    has_telegram: bool


class ProfileResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    display_name: str
    profile_markdown: str
    preferred_stores: list[str]
    avoided_stores: list[str]
    staple_products: list[str]
    shopping_list: list[str]
    custom_rules: list[str]
    email: str | None
    email_digest_enabled: bool
    available_stores: list[str]
    multi_format_stores: dict[str, list[str]]


class UpdateProfileBody(BaseModel):
    display_name: str | None = Field(default=None, max_length=120)
    preferred_stores: list[str] | None = None
    avoided_stores: list[str] | None = None
    staple_products: list[str] | None = None
    shopping_list: list[str] | None = None
    custom_rules: list[str] | None = None
    profile_markdown: str | None = None
    email_digest_enabled: bool | None = None


class ShoppingListResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: list[str]
    suggested_from_history: list[str]
    staple_products: list[str]


class UpdateShoppingListBody(BaseModel):
    items: list[str] = Field(default_factory=list)


class ReceiptReviewBody(BaseModel):
    action: Literal["confirm", "reject"]


class ReceiptReviewResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    receipt_id: uuid.UUID
    status: Literal["confirmed", "rejected"]


class AdviceRequestBody(BaseModel):
    question: str = Field(default="", max_length=600)


class FlyerStoreStatusItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    store_name: str
    label: str
    active_offers: int
    latest_valid_to: date | None
    is_stale: bool


class FlyersStatusResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    stores: list[FlyerStoreStatusItem]
    total_active_offers: int
    stale_count: int


class StoreSpendItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    store: str
    label: str
    visits: int
    total_pln: Decimal


class CategorySpendItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    category: str
    total_pln: Decimal


class PantrySnapshotResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    source_type: PantrySourceType
    captured_at: datetime
    summary_note: str
    items: list[PantryItem] = Field(default_factory=list)


class InsightsResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    days: int
    total_spend_pln: Decimal
    stores: list[StoreSpendItem] = Field(default_factory=list)
    categories: list[CategorySpendItem] = Field(default_factory=list)
    restock_candidates: list[CadenceItem] = Field(default_factory=list)
    top_items: list[CadenceItem] = Field(default_factory=list)
    latest_pantry: PantrySnapshotResponse | None = None
