"""Application settings loaded from environment variables / `.env` (Pydantic Settings v2)."""

import hashlib
from functools import lru_cache
from typing import Annotated, Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


def normalize_asyncpg_url(raw_url: str) -> str:
    """Convert standard `postgresql://` URLs (e.g. Neon, Railway) to `asyncpg`-compatible form.

    - Upgrades `postgresql://` / `postgres://` scheme to `postgresql+asyncpg://`.
    - Translates `sslmode=require` -> `ssl=require` and drops `channel_binding`
      (which `asyncpg` does not accept as a keyword argument).
    """
    parts = urlsplit(raw_url.strip())
    scheme = parts.scheme
    if scheme in ("postgres", "postgresql"):
        scheme = "postgresql+asyncpg"

    query_items = []
    has_ssl = False
    for key, val in parse_qsl(parts.query, keep_blank_values=True):
        lowered = key.lower()
        if lowered == "channel_binding":
            continue
        if lowered == "sslmode":
            if not has_ssl:
                query_items.append(("ssl", val))
                has_ssl = True
            continue
        if lowered == "ssl":
            has_ssl = True
        query_items.append((key, val))

    return urlunsplit((scheme, parts.netloc, parts.path, urlencode(query_items), parts.fragment))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- PostgreSQL ---
    postgres_user: str = "cartpilot"
    postgres_password: SecretStr = SecretStr("cartpilot")
    postgres_db: str = "cartpilot"
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    database_url_override: str | None = Field(default=None, alias="CARTPILOT_DATABASE_URL")
    db_echo: bool = False

    # --- Telegram ---
    telegram_bot_token: SecretStr | None = None
    # NoDecode: read the raw string ("1,2,3") instead of expecting JSON ("[1,2,3]").
    admin_telegram_ids: Annotated[list[int], NoDecode] = Field(default_factory=list)
    # Optional dedicated owner ID for private technical alerts (falls back to first admin ID).
    owner_telegram_id: int | None = None

    # --- LLM ---
    gemini_api_key: SecretStr | None = None
    model_fast: str = "google:gemini-3.5-flash"
    model_reasoning: str = "google:gemini-4-hydrogen"
    model_flyer: str | None = None
    model_fallback: str | None = "google:gemini-3.5-flash-lite"
    model_embedding: str = "gemini-embedding-001"
    embedding_dimensions: int = 768
    embeddings_enabled: bool = True

    # --- Email delivery (SMTP Gmail App Password or Resend API) ---
    email_provider: Literal["auto", "smtp", "resend"] = "auto"
    email_from: str | None = None
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: SecretStr | None = None
    resend_api_key: SecretStr | None = None

    # --- Web API & Auth (FastAPI + Angular SPA) ---
    # Comma-separated whitelisted emails allowed to sign in via 6-digit Magic Code.
    allowed_emails: Annotated[list[str], NoDecode] = Field(default_factory=list)
    auth_secret_key: SecretStr | None = None
    auth_session_days: int = 30
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:4200"]
    )
    # Optional path to built Angular SPA `browser/` directory served by FastAPI.
    frontend_dist_dir: str | None = None

    # --- Punctual GitHub Actions scheduler (runs inside 24/7 Fly.io process) ---
    github_workflow_token: SecretStr | None = None
    github_repo: str = "JustynaSek/CartPilot"
    github_workflow_ref: str = "main"
    scheduler_enabled: bool = True

    # --- Misc ---
    log_level: str = "INFO"

    @field_validator("admin_telegram_ids", mode="before")
    @classmethod
    def _split_admin_ids(cls, value: object) -> object:
        if isinstance(value, str):
            return [int(part) for part in value.split(",") if part.strip()]
        if isinstance(value, int):
            return [value]
        return value

    @field_validator("allowed_emails", mode="before")
    @classmethod
    def _split_allowed_emails(cls, value: object) -> object:
        if isinstance(value, str):
            return [part.strip().lower() for part in value.split(",") if part.strip()]
        if isinstance(value, list):
            return [str(part).strip().lower() for part in value if str(part).strip()]
        return value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_cors_origins(cls, value: object) -> object:
        if isinstance(value, str):
            parsed = [part.strip().rstrip("/") for part in value.split(",") if part.strip()]
            return parsed or ["http://localhost:4200"]
        return value

    @field_validator(
        "owner_telegram_id",
        "email_from",
        "smtp_user",
        "smtp_password",
        "resend_api_key",
        "auth_secret_key",
        "frontend_dist_dir",
        "github_workflow_token",
        mode="before",
    )
    @classmethod
    def _empty_str_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("github_repo", mode="before")
    @classmethod
    def _default_github_repo(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return "JustynaSek/CartPilot"
        return value

    @field_validator("github_workflow_ref", mode="before")
    @classmethod
    def _default_github_workflow_ref(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return "main"
        return value

    @field_validator("email_provider", mode="before")
    @classmethod
    def _default_email_provider(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip().lower()
            return cleaned or "auto"
        return value

    @field_validator("smtp_host", mode="before")
    @classmethod
    def _default_smtp_host(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return "smtp.gmail.com"
        return value

    @field_validator("smtp_port", mode="before")
    @classmethod
    def _default_smtp_port(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return 587
        return value

    @property
    def effective_owner_telegram_id(self) -> int | None:
        """Return the sole Telegram ID that should receive private owner/ops alerts."""
        if self.owner_telegram_id is not None:
            return self.owner_telegram_id
        return self.admin_telegram_ids[0] if self.admin_telegram_ids else None

    @property
    def effective_auth_secret(self) -> str | None:
        """Return signing secret for web Bearer tokens (prefers `AUTH_SECRET_KEY`)."""
        if self.auth_secret_key is not None:
            raw = self.auth_secret_key.get_secret_value().strip()
            if raw:
                return raw
        if self.telegram_bot_token is not None:
            raw_bot = self.telegram_bot_token.get_secret_value().strip()
            if raw_bot:
                return hashlib.sha256(f"cartpilot-web-auth:{raw_bot}".encode()).hexdigest()
        return None

    # Plain @property (not @computed_field): computed fields are included in repr()
    # and model_dump(), which would leak the plaintext password into logs.
    @property
    def database_url(self) -> str:
        """Async SQLAlchemy URL (driver: asyncpg)."""
        if self.database_url_override:
            return normalize_asyncpg_url(self.database_url_override)
        password = self.postgres_password.get_secret_value()
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


@lru_cache
def get_settings() -> Settings:
    """Cached singleton — the `.env` file is parsed only once per process."""
    return Settings()
