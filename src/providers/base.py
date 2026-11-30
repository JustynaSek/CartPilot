"""Abstract `OfferProvider` protocol shared by PDF Vision, HTML, and future flyer providers."""

from datetime import date
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from src.domain.offer_utils import ResolvedOffer


class FlyerIngestionSummary(BaseModel):
    """Structured summary of a provider's extraction run."""

    model_config = ConfigDict(frozen=True)

    store_name: str
    pages_processed: int
    pages_skipped_non_grocery: int = 0
    offers: list[ResolvedOffer] = Field(default_factory=list)
    valid_from: date | None = None
    valid_to: date | None = None


class OfferProvider(Protocol):
    """Contract implemented by all promotional offer sources (PDF Vision, web scrapers, etc.)."""

    async def fetch_offers(self) -> FlyerIngestionSummary: ...
