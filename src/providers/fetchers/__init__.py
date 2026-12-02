"""Automated HTTP flyer fetchers for Polish supermarket chains."""

from src.providers.fetchers.base import (
    DEFAULT_FETCH_HEADERS,
    DiscoveredFlyer,
    FlyerFetcher,
    FlyerPayload,
    compute_flyer_hash,
    download_flyer_payload,
    is_likely_non_grocery,
)
from src.providers.fetchers.registry import FETCHERS, get_fetchers

__all__ = [
    "DEFAULT_FETCH_HEADERS",
    "FETCHERS",
    "DiscoveredFlyer",
    "FlyerFetcher",
    "FlyerPayload",
    "compute_flyer_hash",
    "download_flyer_payload",
    "get_fetchers",
    "is_likely_non_grocery",
]
