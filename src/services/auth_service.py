"""Passwordless Magic-Code authentication & stateless HMAC Bearer sessions for CartPilot Web.

Security properties:
- Strict whitelist: only addresses listed in `ALLOWED_EMAILS` or already belonging to an
  active `users` record can request a login code (prevents unauthorized LLM spend).
- One-time 6-digit code stored strictly as a keyed SHA-256 digest (`auth_codes.code_hash`),
  valid for 15 minutes with a max of 5 failed attempts.
- Stateless HMAC-SHA256 signed Bearer tokens (`<b64url(payload)>.<b64url(sig)>`) valid for
  `AUTH_SESSION_DAYS` (default 30 days) — zero extra JWT dependency, constant-time verify.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from html import escape

from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import Settings, get_settings
from src.db.models import User
from src.db.repositories.auth_code_repo import AuthCodeRepository
from src.db.repositories.user_repo import UserRepository
from src.providers.email import EmailProvider, OutgoingEmail, create_email_provider
from src.services.profile_service import validate_email_address

CODE_TTL_MINUTES = 15
MAX_CODE_ATTEMPTS = 5


class AuthError(Exception):
    """Base error for web authentication failures."""


class EmailNotAllowedError(AuthError):
    """Raised when an email is not on `ALLOWED_EMAILS` and not an active DB user."""


class EmailDeliveryUnavailableError(AuthError):
    """Raised when no `EmailProvider` is configured to send login codes."""


class InvalidAuthCodeError(AuthError):
    """Raised when a login code is missing, expired, exhausted, or incorrect."""


class InvalidSessionTokenError(AuthError):
    """Raised when a Bearer session token is malformed, expired, or has a bad signature."""


class AuthSessionResult(BaseModel):
    """Returned after verifying a 6-digit login code."""

    model_config = ConfigDict(frozen=True)

    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user_id: uuid.UUID
    email: str
    display_name: str


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode(encoded + padding)


def _hash_login_code(email: str, code: str, secret: str) -> str:
    msg = f"otp:{email.strip().lower()}:{code.strip()}".encode()
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def issue_session_token(
    user_id: uuid.UUID,
    *,
    secret: str,
    ttl_days: int = 30,
    now: datetime | None = None,
) -> tuple[str, datetime]:
    """Create a signed stateless Bearer token and its UTC expiration timestamp."""
    ref_now = now or datetime.now(UTC)
    expires_at = ref_now + timedelta(days=ttl_days)
    payload = {
        "sub": str(user_id),
        "exp": int(expires_at.timestamp()),
        "v": 1,
    }
    payload_b64 = _b64url_encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    sig = hmac.new(secret.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{payload_b64}.{_b64url_encode(sig)}", expires_at


def verify_session_token(
    token: str,
    *,
    secret: str,
    now: datetime | None = None,
) -> uuid.UUID:
    """Validate a Bearer token's signature and expiry, returning the embedded `user_id`."""
    parts = token.strip().split(".")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise InvalidSessionTokenError("Nieprawidłowy token sesji.")

    payload_b64, sig_b64 = parts
    expected_sig = _b64url_encode(
        hmac.new(secret.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).digest()
    )
    if not hmac.compare_digest(sig_b64, expected_sig):
        raise InvalidSessionTokenError("Nieprawidłowy podpis tokena sesji.")

    try:
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        user_id = uuid.UUID(str(payload["sub"]))
        exp_ts = int(payload["exp"])
    except Exception as exc:
        raise InvalidSessionTokenError("Uszkodzony token sesji.") from exc

    ref_now = now or datetime.now(UTC)
    if exp_ts <= int(ref_now.timestamp()):
        raise InvalidSessionTokenError("Sesja wygasła — zaloguj się ponownie.")
    return user_id


def render_login_code_email(*, email: str, code: str) -> OutgoingEmail:
    """Render a crisp, mobile-friendly Polish email containing the 6-digit login code."""
    subject = f"🔐 CartPilot — Twój kod logowania: {code}"
    text_body = (
        f"Twój jednorazowy kod logowania do CartPilot: {code}\n\n"
        f"Kod jest ważny przez {CODE_TTL_MINUTES} minut.\n"
        "Jeśli to nie Ty próbowałeś(aś) się zalogować, zignoruj tę wiadomość."
    )
    html_body = (
        "<!DOCTYPE html><html lang='pl'><head><meta charset='utf-8'></head>"
        '<body style="margin:0;padding:20px;background:#f9fafb;'
        'font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif;'
        'color:#111827;">'
        '<div style="max-width:460px;margin:0 auto;background:#ffffff;border:1px solid #e5e7eb;'
        'border-radius:12px;padding:24px;">'
        '<h2 style="margin:0 0 12px;font-size:20px;">🛒 Logowanie do CartPilot</h2>'
        '<p style="margin:0 0 16px;font-size:15px;color:#374151;">'
        "Wpisz poniższy jednorazowy kod w przeglądarce:</p>"
        '<div style="background:#f3f4f6;border-radius:10px;padding:16px;text-align:center;'
        'font-size:32px;font-weight:700;letter-spacing:8px;color:#111827;">'
        f"{escape(code)}</div>"
        f'<p style="margin:16px 0 0;font-size:13px;color:#6b7280;">'
        f"Kod wygasa za {CODE_TTL_MINUTES} minut. Jeśli nie prosiłeś(aś) o logowanie, "
        "po prostu zignoruj tego maila.</p>"
        "</div></body></html>"
    )
    return OutgoingEmail(
        to=email,
        subject=subject,
        html_body=html_body,
        text_body=text_body,
    )


class AuthService:
    """Coordinates whitelisted email magic-code login and Bearer session verification."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        settings: Settings | None = None,
        email_provider: EmailProvider | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._users = UserRepository(session)
        self._codes = AuthCodeRepository(session)
        self._email_provider = email_provider or create_email_provider(self._settings)

    def _require_secret(self) -> str:
        secret = self._settings.effective_auth_secret
        if not secret:
            raise RuntimeError(
                "AUTH_SECRET_KEY (or TELEGRAM_BOT_TOKEN fallback) must be configured for web auth."
            )
        return secret

    async def is_email_allowed(self, normalized_email: str) -> bool:
        """Check whether `normalized_email` is on `ALLOWED_EMAILS` or an active DB user."""
        if normalized_email in self._settings.allowed_emails:
            return True
        existing = await self._users.get_by_email(normalized_email)
        return existing is not None and existing.is_active

    async def request_login_code(
        self,
        raw_email: str,
        *,
        now: datetime | None = None,
    ) -> datetime:
        """Validate whitelist, store a hashed 6-digit OTP, and email it to the user."""
        email = validate_email_address(raw_email)
        if not await self.is_email_allowed(email):
            raise EmailNotAllowedError(
                "Ten adres e-mail nie ma jeszcze dostępu do CartPilota. "
                "Poproś właściciela aplikacji o dodanie do listy dozwolonych adresów."
            )
        if self._email_provider is None:
            raise EmailDeliveryUnavailableError(
                "Wysyłka e-maili (SMTP / Resend) nie jest jeszcze skonfigurowana na serwerze."
            )

        secret = self._require_secret()
        ref_now = now or datetime.now(UTC)
        expires_at = ref_now + timedelta(minutes=CODE_TTL_MINUTES)
        code = f"{secrets.randbelow(1_000_000):06d}"

        await self._codes.create(
            email=email,
            code_hash=_hash_login_code(email, code, secret),
            expires_at=expires_at,
        )
        await self._email_provider.send(render_login_code_email(email=email, code=code))
        return expires_at

    async def verify_login_code(
        self,
        raw_email: str,
        raw_code: str,
        *,
        now: datetime | None = None,
    ) -> AuthSessionResult:
        """Verify a 6-digit OTP, activate/fetch the user, and return a signed Bearer token."""
        email = validate_email_address(raw_email)
        if not await self.is_email_allowed(email):
            raise EmailNotAllowedError("Ten adres e-mail nie ma dostępu do aplikacji.")

        code = "".join(ch for ch in raw_code if ch.isdigit())
        if len(code) != 6:
            raise InvalidAuthCodeError("Kod logowania musi składać się z 6 cyfr.")

        ref_now = now or datetime.now(UTC)
        latest = await self._codes.get_latest_active(email, now=ref_now)
        if latest is None:
            raise InvalidAuthCodeError("Kod wygasł lub nie istnieje — wyślij nowy kod.")
        if latest.attempts >= MAX_CODE_ATTEMPTS:
            raise InvalidAuthCodeError("Przekroczono limit prób — wyślij nowy kod logowania.")

        secret = self._require_secret()
        expected_hash = _hash_login_code(email, code, secret)
        if not hmac.compare_digest(latest.code_hash, expected_hash):
            await self._codes.increment_attempts(latest)
            raise InvalidAuthCodeError("Nieprawidłowy kod logowania.")

        await self._codes.mark_consumed(latest, now=ref_now)
        user, _ = await self._users.get_or_create_by_email(email, is_active=True)
        token, expires_at = issue_session_token(
            user.id,
            secret=secret,
            ttl_days=self._settings.auth_session_days,
            now=ref_now,
        )
        return AuthSessionResult(
            access_token=token,
            expires_at=expires_at,
            user_id=user.id,
            email=user.email or email,
            display_name=user.display_name,
        )

    async def get_user_from_token(
        self,
        token: str,
        *,
        now: datetime | None = None,
    ) -> User:
        """Resolve an active `User` from a Bearer token or raise `InvalidSessionTokenError`."""
        secret = self._require_secret()
        user_id = verify_session_token(token, secret=secret, now=now)
        user = await self._users.get_by_id(user_id)
        if user is None or not user.is_active:
            raise InvalidSessionTokenError("Konto użytkownika jest nieaktywne.")
        return user
