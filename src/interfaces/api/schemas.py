"""Pydantic v2 request and response schemas for the CartPilot REST API."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field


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

    profile_markdown: str
    preferred_stores: list[str]
    avoided_stores: list[str]
    staple_products: list[str]
    custom_rules: list[str]
    email: str | None
    email_digest_enabled: bool
    available_stores: list[str]
    multi_format_stores: dict[str, list[str]]


class UpdateProfileBody(BaseModel):
    preferred_stores: list[str] | None = None
    avoided_stores: list[str] | None = None
    staple_products: list[str] | None = None
    custom_rules: list[str] | None = None
    profile_markdown: str | None = None
    email_digest_enabled: bool | None = None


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
