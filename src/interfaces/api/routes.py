"""Thin REST endpoints for CartPilot Web (zero SQL and zero AI calls live here)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import Settings
from src.db.models import User
from src.domain.offer_utils import MULTI_FORMAT_STORES
from src.domain.schemas import ShoppingAdviceOutput
from src.interfaces.api.deps import (
    get_advisor_service,
    get_app_settings,
    get_briefing_service,
    get_current_user,
    get_db_session,
    get_email_provider,
    get_ingestion_service,
)
from src.interfaces.api.schemas import (
    AdviceRequestBody,
    AuthSessionResponse,
    CategorySpendItem,
    CurrentUserResponse,
    FlyersStatusResponse,
    FlyerStoreStatusItem,
    InsightsResponse,
    PantrySnapshotResponse,
    ProfileResponse,
    ReceiptReviewBody,
    ReceiptReviewResponse,
    RequestCodeBody,
    RequestCodeResponse,
    ShoppingListResponse,
    StoreSpendItem,
    UpdateProfileBody,
    UpdateShoppingListBody,
    VerifyCodeBody,
)
from src.providers.email import EmailProvider
from src.providers.fetchers import FETCHERS
from src.services.advisor_service import AdvisorService
from src.services.auth_service import (
    AuthService,
    EmailDeliveryUnavailableError,
    EmailNotAllowedError,
    InvalidAuthCodeError,
)
from src.services.briefing_service import BriefingService
from src.services.flyer_service import FlyerService
from src.services.ingestion_service import IngestionOutcome, IngestionService
from src.services.profile_service import ProfileService
from src.services.telemetry import TRANSIENT_MODEL_ERRORS

router = APIRouter(prefix="/api", tags=["cartpilot"])

MAX_UPLOAD_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MB hard guard per photo in RAM
MAX_COMBINED_PHOTOS = 5


async def _read_validated_image(file: UploadFile) -> tuple[bytes, str]:
    """Validate an uploaded image file and read its raw bytes strictly into RAM."""
    media_type = (file.content_type or "").split(";", 1)[0].strip().lower()
    if not media_type.startswith("image/"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Obsługujemy wyłącznie pliki graficzne (JPG, PNG, WEBP, HEIC).",
        )

    image_bytes = await file.read(MAX_UPLOAD_IMAGE_BYTES + 1)
    if not image_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Przesłany plik jest pusty.",
        )
    if len(image_bytes) > MAX_UPLOAD_IMAGE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Zdjęcie jest zbyt duże (maksymalnie 10 MB).",
        )
    return image_bytes, media_type

DEFAULT_ADVICE_QUESTION = (
    "Co dzisiaj warto kupić i do którego sklepu najlepiej pojechać na podstawie "
    "moich stałych produktów, kończących się zapasów i aktualnych promocji?"
)


@router.post("/auth/request-code", response_model=RequestCodeResponse)
async def request_login_code(
    body: RequestCodeBody,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    email_provider: Annotated[EmailProvider | None, Depends(get_email_provider)],
) -> RequestCodeResponse:
    """Send a one-time 6-digit login code to a whitelisted email address."""
    auth_service = AuthService(session, settings=settings, email_provider=email_provider)
    try:
        expires_at = await auth_service.request_login_code(body.email)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except EmailNotAllowedError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    except (EmailDeliveryUnavailableError, RuntimeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    return RequestCodeResponse(
        message="Wysłaliśmy 6-cyfrowy kod logowania na Twój adres e-mail.",
        expires_at=expires_at,
    )


@router.post("/auth/verify-code", response_model=AuthSessionResponse)
async def verify_login_code(
    body: VerifyCodeBody,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> AuthSessionResponse:
    """Verify a 6-digit email login code and return a 30-day Bearer session token."""
    auth_service = AuthService(session, settings=settings)
    try:
        result = await auth_service.verify_login_code(body.email, body.code)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except EmailNotAllowedError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    except InvalidAuthCodeError as exc:
        # Persist incremented failed-attempt counter even though we return HTTP 401.
        await session.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

    return AuthSessionResponse(
        access_token=result.access_token,
        token_type=result.token_type,
        expires_at=result.expires_at,
        user_id=result.user_id,
        email=result.email,
        display_name=result.display_name,
    )


@router.get("/me", response_model=CurrentUserResponse)
async def get_me(
    current_user: Annotated[User, Depends(get_current_user)],
) -> CurrentUserResponse:
    """Return basic identity and notification status for the signed-in user."""
    prefs = current_user.notification_prefs or {}
    return CurrentUserResponse(
        id=current_user.id,
        email=current_user.email,
        display_name=current_user.display_name,
        email_digest_enabled=bool(prefs.get("email_digest", False)),
        has_telegram=current_user.telegram_id is not None,
    )


@router.get("/profile", response_model=ProfileResponse)
async def get_profile(
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> ProfileResponse:
    """Return the signed-in user's shopping profile, staple products, and store metadata."""
    profile_service = ProfileService(session, settings=settings)
    profile = await profile_service.get_profile(current_user.id)
    email, email_enabled = await profile_service.get_email_settings(current_user.id)
    return ProfileResponse(
        display_name=current_user.display_name,
        profile_markdown=profile.profile_markdown,
        preferred_stores=profile.preferred_stores,
        avoided_stores=profile.avoided_stores,
        staple_products=profile.staple_products,
        shopping_list=profile.shopping_list,
        custom_rules=profile.custom_rules,
        email=email,
        email_digest_enabled=email_enabled,
        available_stores=sorted(FETCHERS),
        multi_format_stores={k: list(v) for k, v in MULTI_FORMAT_STORES.items()},
    )


@router.put("/profile", response_model=ProfileResponse)
async def update_profile(
    body: UpdateProfileBody,
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> ProfileResponse:
    """Deterministically update profile stores, staples, rules, name, and email toggle."""
    profile_service = ProfileService(session, settings=settings)
    display_name = current_user.display_name
    if body.display_name is not None:
        try:
            display_name = await profile_service.set_display_name(
                current_user.id, body.display_name
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc

    updated = await profile_service.update_profile_direct(
        current_user.id,
        preferred_stores=body.preferred_stores,
        avoided_stores=body.avoided_stores,
        staple_products=body.staple_products,
        shopping_list=body.shopping_list,
        custom_rules=body.custom_rules,
        profile_markdown=body.profile_markdown,
    )
    if body.email_digest_enabled is not None:
        await profile_service.set_email_digest_enabled(current_user.id, body.email_digest_enabled)

    email, email_enabled = await profile_service.get_email_settings(current_user.id)
    return ProfileResponse(
        display_name=display_name,
        profile_markdown=updated.profile_markdown,
        preferred_stores=updated.preferred_stores,
        avoided_stores=updated.avoided_stores,
        staple_products=updated.staple_products,
        shopping_list=updated.shopping_list,
        custom_rules=updated.custom_rules,
        email=email,
        email_digest_enabled=email_enabled,
        available_stores=sorted(FETCHERS),
        multi_format_stores={k: list(v) for k, v in MULTI_FORMAT_STORES.items()},
    )


@router.get("/shopping-list", response_model=ShoppingListResponse)
async def get_shopping_list(
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    briefing_service: Annotated[BriefingService, Depends(get_briefing_service)],
) -> ShoppingListResponse:
    """Return user's 'running low' list, staple products, and receipt/pantry restock hints."""
    profile = await ProfileService(session, settings=settings).get_profile(current_user.id)
    suggested = await briefing_service.collect_restock_signals(current_user.id)
    return ShoppingListResponse(
        items=profile.shopping_list,
        suggested_from_history=suggested,
        staple_products=profile.staple_products,
    )


@router.put("/shopping-list", response_model=ShoppingListResponse)
async def update_shopping_list(
    body: UpdateShoppingListBody,
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    briefing_service: Annotated[BriefingService, Depends(get_briefing_service)],
) -> ShoppingListResponse:
    """Replace the user's 'running low' shopping list (zero LLM cost)."""
    profile_service = ProfileService(session, settings=settings)
    cleaned = await profile_service.set_shopping_list(current_user.id, body.items)
    profile = await profile_service.get_profile(current_user.id)
    suggested = await briefing_service.collect_restock_signals(current_user.id)
    return ShoppingListResponse(
        items=cleaned,
        suggested_from_history=suggested,
        staple_products=profile.staple_products,
    )


@router.post("/photos", response_model=IngestionOutcome)
async def upload_photo(
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    ingestion_service: Annotated[IngestionService, Depends(get_ingestion_service)],
    file: Annotated[UploadFile, File()],
) -> IngestionOutcome:
    """Analyze a receipt or fridge/pantry photo strictly in RAM (never persisted to disk)."""
    image_bytes, media_type = await _read_validated_image(file)

    try:
        outcome = await ingestion_service.process_photo(
            current_user,
            image_bytes,
            media_type=media_type,
            trigger_type="web_photo",
        )
        if outcome.status == "receipt_confirmed":
            await ProfileService(session, settings=settings).maybe_auto_refresh_profile(
                current_user.id
            )
    except TRANSIENT_MODEL_ERRORS as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Model AI jest chwilowo przeciążony — spróbuj ponownie za chwilę.",
        ) from exc

    return outcome


@router.post("/photos/combined", response_model=IngestionOutcome)
async def upload_photos_combined(
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    ingestion_service: Annotated[IngestionService, Depends(get_ingestion_service)],
    files: Annotated[list[UploadFile], File()],
) -> IngestionOutcome:
    """Analyze 1..5 photos of ONE long receipt or ONE fridge/pantry in a single Vision call."""
    if not files:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Wybierz co najmniej jedno zdjęcie.",
        )
    if len(files) > MAX_COMBINED_PHOTOS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Możesz połączyć maksymalnie {MAX_COMBINED_PHOTOS} zdjęć naraz.",
        )

    images = [await _read_validated_image(f) for f in files]

    try:
        outcome = await ingestion_service.process_photos_combined(
            current_user,
            images,
            trigger_type="web_photo",
        )
        if outcome.status == "receipt_confirmed":
            await ProfileService(session, settings=settings).maybe_auto_refresh_profile(
                current_user.id
            )
    except TRANSIENT_MODEL_ERRORS as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Model AI jest chwilowo przeciążony — spróbuj ponownie za chwilę.",
        ) from exc

    return outcome


@router.post("/receipts/{receipt_id}/review", response_model=ReceiptReviewResponse)
async def review_receipt(
    receipt_id: uuid.UUID,
    body: ReceiptReviewBody,
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> ReceiptReviewResponse:
    """Confirm a pending receipt (saving price benchmarks) or reject and delete it."""
    new_status = "confirmed" if body.action == "confirm" else "rejected"
    profile_service = ProfileService(session, settings=settings)
    updated = await profile_service.set_receipt_status(current_user.id, receipt_id, new_status)
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Nie znaleziono paragonu do zatwierdzenia.",
        )
    if new_status == "confirmed":
        await profile_service.maybe_auto_refresh_profile(current_user.id)
    return ReceiptReviewResponse(receipt_id=receipt_id, status=new_status)


@router.post("/advice", response_model=ShoppingAdviceOutput)
async def post_advice(
    body: AdviceRequestBody,
    current_user: Annotated[User, Depends(get_current_user)],
    advisor_service: Annotated[AdvisorService, Depends(get_advisor_service)],
) -> ShoppingAdviceOutput:
    """Ask the Shopping Advisor where to shop based on active flyers and user profile."""
    question = body.question.strip() or DEFAULT_ADVICE_QUESTION
    try:
        return await advisor_service.get_advice(
            current_user.id,
            question,
            trigger_type="web_chat",
        )
    except TRANSIENT_MODEL_ERRORS as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Model AI jest chwilowo przeciążony — spróbuj ponownie za chwilę.",
        ) from exc


@router.get("/flyers/status", response_model=FlyersStatusResponse)
async def get_flyers_status(
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> FlyersStatusResponse:
    """Return freshness and active offer counts across all monitored supermarket chains."""
    del current_user  # authenticated access guard
    freshness = await FlyerService(session, settings=settings).get_store_freshness()
    items = [
        FlyerStoreStatusItem(
            store_name=row.store_name,
            label=row.store_name.replace("_", " ").title(),
            active_offers=row.active_offers,
            latest_valid_to=row.latest_valid_to,
            is_stale=row.is_stale,
        )
        for row in freshness
    ]
    return FlyersStatusResponse(
        stores=items,
        total_active_offers=sum(i.active_offers for i in items),
        stale_count=sum(1 for i in items if i.is_stale),
    )


@router.get("/insights", response_model=InsightsResponse)
async def get_insights(
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    days: Annotated[int, Query(ge=7, le=120)] = 30,
) -> InsightsResponse:
    """Return purchase cadence, latest fridge snapshot, and 30-day receipt spend stats."""
    profile_service = ProfileService(session, settings=settings)
    cadence = await profile_service.get_cadence_report(current_user.id)
    stats = await profile_service.get_stats(current_user.id, days=days)
    pantry = await profile_service.get_latest_pantry_snapshot(current_user.id)

    return InsightsResponse(
        days=stats.days,
        total_spend_pln=stats.total_spend_pln,
        stores=[
            StoreSpendItem(
                store=s.store,
                label=s.store.replace("_", " ").title(),
                visits=s.visits,
                total_pln=s.total_pln,
            )
            for s in stats.stores
        ],
        categories=[
            CategorySpendItem(category=c.category, total_pln=c.total_pln)
            for c in stats.categories
        ],
        restock_candidates=cadence.restock_candidates,
        top_items=cadence.top_items,
        latest_pantry=(
            PantrySnapshotResponse(
                source_type=pantry.source_type,
                captured_at=pantry.captured_at,
                summary_note=pantry.summary_note,
                items=pantry.items,
            )
            if pantry is not None
            else None
        ),
    )
