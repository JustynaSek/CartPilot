"""Centralized, provider-agnostic LLM model registry.

Reads model identifiers from `Settings` (`MODEL_FAST`, `MODEL_REASONING`, `MODEL_EMBEDDING`)
so no agent module ever hardcodes a model name or provider.
"""

from typing import Literal

from pydantic_ai.models import Model

from src.core.config import Settings, get_settings

ModelRef = Model | str
ModelTier = Literal["fast", "reasoning", "flyer"]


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
    """Resolve an explicit model override (e.g. `TestModel` in tests) or fall back to config."""
    if override is not None:
        return override
    if tier == "reasoning":
        return get_reasoning_model(settings)
    if tier == "flyer":
        return get_flyer_model(settings)
    return get_fast_model(settings)
