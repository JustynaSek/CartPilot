"""Pluggable email delivery providers (SMTP / Gmail App Password + Resend API).

`SmtpEmailProvider` offloads blocking `smtplib` I/O to a worker thread via
`asyncio.to_thread` so the asyncio event loop stays responsive.
"""

from __future__ import annotations

import asyncio
import smtplib
from email.message import EmailMessage as MimeEmailMessage
from typing import Protocol

import httpx
from pydantic import BaseModel, ConfigDict

from src.core.config import Settings

RESEND_EMAILS_URL = "https://api.resend.com/emails"


class OutgoingEmail(BaseModel):
    """Structured outgoing email payload shared across providers."""

    model_config = ConfigDict(frozen=True)

    to: str
    subject: str
    html_body: str
    text_body: str


class EmailProvider(Protocol):
    """Protocol implemented by all CartPilot email transports."""

    async def send(self, message: OutgoingEmail) -> None: ...


class SmtpEmailProvider:
    """Async wrapper over standard-library SMTP (works with Gmail App Passwords, 0 PLN)."""

    def __init__(
        self,
        *,
        host: str,
        port: int,
        username: str,
        password: str,
        from_address: str,
        timeout_seconds: float = 20.0,
    ) -> None:
        self._host = host
        self._port = port
        self._username = username
        self._password = password
        self._from_address = from_address
        self._timeout = timeout_seconds

    def _build_mime(self, message: OutgoingEmail) -> MimeEmailMessage:
        mime = MimeEmailMessage()
        mime["From"] = self._from_address
        mime["To"] = message.to
        mime["Subject"] = message.subject
        mime.set_content(message.text_body, subtype="plain", charset="utf-8")
        mime.add_alternative(message.html_body, subtype="html", charset="utf-8")
        return mime

    def _send_sync(self, message: OutgoingEmail) -> None:
        mime = self._build_mime(message)
        if self._port == 465:
            with smtplib.SMTP_SSL(self._host, self._port, timeout=self._timeout) as smtp:
                smtp.login(self._username, self._password)
                smtp.send_message(mime)
            return

        with smtplib.SMTP(self._host, self._port, timeout=self._timeout) as smtp:
            smtp.ehlo()
            smtp.starttls()
            smtp.ehlo()
            smtp.login(self._username, self._password)
            smtp.send_message(mime)

    async def send(self, message: OutgoingEmail) -> None:
        await asyncio.to_thread(self._send_sync, message)


class ResendEmailProvider:
    """HTTP email provider backed by the Resend REST API (requires verified custom domain)."""

    def __init__(
        self,
        *,
        api_key: str,
        from_address: str,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._api_key = api_key
        self._from_address = from_address
        self._external_client = http_client

    async def send(self, message: OutgoingEmail) -> None:
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "from": self._from_address,
            "to": [message.to],
            "subject": message.subject,
            "html": message.html_body,
            "text": message.text_body,
        }
        if self._external_client is not None:
            response = await self._external_client.post(
                RESEND_EMAILS_URL, headers=headers, json=payload
            )
            response.raise_for_status()
            return

        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.post(RESEND_EMAILS_URL, headers=headers, json=payload)
            response.raise_for_status()


def create_email_provider(
    settings: Settings,
    *,
    http_client: httpx.AsyncClient | None = None,
) -> EmailProvider | None:
    """Instantiate the configured `EmailProvider` from `Settings`, or `None` if unconfigured."""
    mode = settings.email_provider

    def _build_smtp() -> SmtpEmailProvider | None:
        if not settings.smtp_user or settings.smtp_password is None:
            return None
        password = settings.smtp_password.get_secret_value().strip()
        if not password:
            return None
        from_addr = settings.email_from or f"CartPilot <{settings.smtp_user}>"
        return SmtpEmailProvider(
            host=settings.smtp_host,
            port=settings.smtp_port,
            username=settings.smtp_user,
            password=password,
            from_address=from_addr,
        )

    def _build_resend() -> ResendEmailProvider | None:
        if settings.resend_api_key is None:
            return None
        api_key = settings.resend_api_key.get_secret_value().strip()
        if not api_key:
            return None
        from_addr = settings.email_from or "CartPilot <onboarding@resend.dev>"
        return ResendEmailProvider(
            api_key=api_key,
            from_address=from_addr,
            http_client=http_client,
        )

    if mode == "smtp":
        return _build_smtp()
    if mode == "resend":
        return _build_resend()
    return _build_smtp() or _build_resend()
