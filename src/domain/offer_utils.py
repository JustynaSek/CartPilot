"""Deterministic helpers for promotional offers: store normalization, dates, and SHA-256 hash."""

import hashlib
import re
import unicodedata
from datetime import date, timedelta
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from src.domain.schemas import OfferExtraction

_TWO_PLACES = Decimal("0.01")

# Chains with physically distinct store formats and separate promotional flyers.
MULTI_FORMAT_STORES: dict[str, tuple[str, ...]] = {
    "stokrotka": ("express", "market", "supermarket"),
    "auchan": ("supermarket", "hipermarket"),
}

_STORE_DISPLAY_OVERRIDES: dict[str, str] = {
    "zabka": "Żabka",
    "frac": "FRAC",
}


class ResolvedOffer(BaseModel):
    """Validated offer ready for DB persistence (all dates and `source_hash` resolved)."""

    model_config = ConfigDict(frozen=True)

    store_name: str
    store_format: str = ""
    product_name: str
    normalized_name: str
    category: str
    promo_price: Decimal | None
    regular_price: Decimal | None
    unit_price_normalized: Decimal | None
    unit: str
    conditions: str | None
    valid_from: date
    valid_to: date
    source_hash: str


def normalize_store_name(raw: str) -> str:
    """Normalize store name to ASCII `snake_case` (e.g. `'Delikatesy Centrum'` -> `'delikatesy_centrum'`)."""  # noqa: E501
    # Map Polish ł/Ł explicitly since NFKD does not decompose them into l/L.
    cleaned = raw.strip().lower().replace("ł", "l")
    ascii_only = unicodedata.normalize("NFKD", cleaned).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "_", ascii_only).strip("_")
    return slug[:80] or "inne"


def normalize_store_format(raw: str | None) -> str:
    """Normalize optional store format (`''` means chain-wide / standard format)."""
    if not raw:
        return ""
    cleaned = raw.strip().lower().replace("ł", "l")
    ascii_only = unicodedata.normalize("NFKD", cleaned).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "_", ascii_only).strip("_")
    return slug[:40]


def format_store_label(store_name: str, store_format: str = "") -> str:
    """Human-readable store label (e.g. `'Stokrotka Express'`, `'Żabka'`, `'FRAC'`)."""
    normalized = store_name.strip().lower()
    base = _STORE_DISPLAY_OVERRIDES.get(
        normalized, store_name.replace("_", " ").strip().title()
    )
    fmt = normalize_store_format(store_format)
    if not fmt:
        return base
    return f"{base} {fmt.replace('_', ' ').title()}"


def compute_offer_hash(
    *,
    store_name: str,
    normalized_name: str,
    promo_price: Decimal | None,
    valid_from: date,
    valid_to: date,
    conditions: str | None = None,
    store_format: str = "",
) -> str:
    """Deterministic 64-char SHA-256 deduplication key matching `offers.source_hash`."""
    price_str = f"{promo_price.quantize(_TWO_PLACES):.2f}" if promo_price is not None else "none"
    cond_str = (conditions or "").strip().lower()
    norm_fmt = normalize_store_format(store_format)
    parts = [
        store_name.strip().lower(),
        normalized_name.strip().lower(),
        price_str,
        valid_from.isoformat(),
        valid_to.isoformat(),
        cond_str,
    ]
    if norm_fmt:
        parts.append(f"fmt:{norm_fmt}")
    payload = "|".join(parts)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def resolve_offer(
    offer: OfferExtraction,
    *,
    store_name: str,
    store_format: str = "",
    default_valid_from: date,
    default_valid_to: date,
) -> ResolvedOffer:
    """Apply fallback dates and compute `source_hash` for an extracted offer."""
    norm_store = normalize_store_name(store_name)
    norm_fmt = normalize_store_format(store_format)
    v_from = offer.valid_from or default_valid_from
    v_to = offer.valid_to or default_valid_to
    if v_to < v_from:
        v_to = v_from + timedelta(days=6)

    promo_q = offer.promo_price.quantize(_TWO_PLACES) if offer.promo_price is not None else None
    reg_q = offer.regular_price.quantize(_TWO_PLACES) if offer.regular_price is not None else None
    unit_q = (
        offer.unit_price_normalized.quantize(_TWO_PLACES)
        if offer.unit_price_normalized is not None
        else None
    )

    source_hash = compute_offer_hash(
        store_name=norm_store,
        store_format=norm_fmt,
        normalized_name=offer.normalized_name,
        promo_price=promo_q,
        valid_from=v_from,
        valid_to=v_to,
        conditions=offer.conditions,
    )
    return ResolvedOffer(
        store_name=norm_store,
        store_format=norm_fmt,
        product_name=offer.product_name[:255],
        normalized_name=offer.normalized_name[:160],
        category=offer.category[:60],
        promo_price=promo_q,
        regular_price=reg_q,
        unit_price_normalized=unit_q,
        unit=offer.unit[:20],
        conditions=offer.conditions,
        valid_from=v_from,
        valid_to=v_to,
        source_hash=source_hash,
    )
