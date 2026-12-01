"""Centralized, provider-agnostic LLM model registry.

Reads model identifiers from `Settings` (`MODEL_FAST`, `MODEL_REASONING`, `MODEL_EMBEDDING`)
so no agent module ever hardcodes a model name or provider.
"""

from typing import Literal

from pydantic_ai.exceptions import (
    ModelOverloadedError,
    ModelServerError,
    ModelTimeoutError,
    ModelUnavailableError,
)
from pydantic_ai.models import Model
from pydantic_ai.models.fallback import FallbackModel

from src.core.config import Settings, get_settings

ModelRef = Model | str
ModelTier = Literal["fast", "reasoning", "flyer"]

_FALLBACK_ON: tuple[type[Exception], ...] = (
    ModelUnavailableError,
    ModelOverloadedError,
    ModelTimeoutError,
    ModelServerError,
)


def get_fast_model(settings: Settings | None = None) -> str:
    """Return the configured fast/multimodal model string (e.g. `google:gemini-3.5-flash`)."""
    return (settings or get_settings()).model_fast


def get_reasoning_model(settings: Settings | None = None) -> str:
    """Return the configured reasoning model string (e.g. `google:gemini-4-hydrogen`)."""
    return (settings or get_settings()).model_reasoning


def get_flyer_model(settings: Settings | None = None) -> str:
    """Return the configured flyer vision model (falls back to `MODEL_FAST` when unset)."""
    cfg = settings or get_settings()
    return cfg.model_flyer or cfg.model_fast


def get_embedding_model(settings: Settings | None = None) -> str:
    """Return the configured embedding model name (e.g. `gemini-embedding-001`)."""
    return (settings or get_settings()).model_embedding


def resolve_model(
    override: ModelRef | None = None,
    *,
    tier: ModelTier = "fast",
    settings: Settings | None = None,
) -> ModelRef:
    """Resolve an explicit override or build a `FallbackModel` for transient 503 resilience."""
    if override is not None:
        return override

    cfg = settings or get_settings()
    if tier == "reasoning":
        primary = get_reasoning_model(cfg)
    elif tier == "flyer":
        primary = get_flyer_model(cfg)
    else:
        primary = get_fast_model(cfg)

    fallback = (cfg.model_fallback or "").strip() or None
    if fallback is not None and fallback != primary:
        return FallbackModel(primary, fallback, fallback_on=_FALLBACK_ON)
    return primary
