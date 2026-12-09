"""FastAPI Dependency Injection providers (DB session, Settings, Auth Guard, Services)."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import Settings, get_settings
from src.core.database import SessionFactory
from src.db.models import User
from src.providers.email import EmailProvider, create_email_provider
from src.services.advisor_service import AdvisorService
from src.services.auth_service import AuthService, InvalidSessionTokenError
from src.services.briefing_service import BriefingService
from src.services.ingestion_service import IngestionService

_bearer_scheme = HTTPBearer(auto_error=False)


def get_app_settings() -> Settings:
    """Provide application settings (easily overridden in tests via `dependency_overrides`)."""
    return get_settings()


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """Yield one async SQLAlchemy session per HTTP request with commit/rollback handling."""
    async with SessionFactory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


def get_email_provider(
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> EmailProvider | None:
    """Provide the configured `EmailProvider` (SMTP or Resend), or `None` if unconfigured."""
    return create_email_provider(settings)


def get_advisor_service(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> AdvisorService:
    """Provide `AdvisorService` wired to the request DB session."""
    return AdvisorService(session, settings=settings)


def get_ingestion_service(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> IngestionService:
    """Provide `IngestionService` for in-memory receipt/pantry photo processing."""
    return IngestionService(session, settings=settings)


def get_briefing_service(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> BriefingService:
    """Provide `BriefingService` for automatic restock suggestions from receipts/pantry."""
    return BriefingService(session, settings=settings)


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> User:
    """Authenticate an incoming request via `Authorization: Bearer <token>` (like an AuthGuard)."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Wymagane logowanie (brak tokena Bearer).",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        return await AuthService(session, settings=settings).get_user_from_token(
            credentials.credentials
        )
    except InvalidSessionTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
