"""Registry mapping normalized store slugs to their automated `FlyerFetcher` instances."""

from __future__ import annotations

from src.providers.fetchers.aldi import AldiFetcher
from src.providers.fetchers.base import FlyerFetcher
from src.providers.fetchers.biedronka import BiedronkaFetcher
from src.providers.fetchers.delikatesy_centrum import DelikatesyCentrumFetcher
from src.providers.fetchers.dino import DinoFetcher
from src.providers.fetchers.frac import FracFetcher
from src.providers.fetchers.kaufland import KauflandFetcher
from src.providers.fetchers.lidl import LidlFetcher
from src.providers.fetchers.stokrotka import StokrotkaFetcher
from src.providers.fetchers.zabka import ZabkaFetcher

FETCHERS: dict[str, FlyerFetcher] = {
    "biedronka": BiedronkaFetcher(),
    "kaufland": KauflandFetcher(),
    "lidl": LidlFetcher(),
    "dino": DinoFetcher(),
    "delikatesy_centrum": DelikatesyCentrumFetcher(),
    "stokrotka": StokrotkaFetcher(),
    "aldi": AldiFetcher(),
    "zabka": ZabkaFetcher(),
    "frac": FracFetcher(),
}


def get_fetchers(store_names: list[str] | None = None) -> list[FlyerFetcher]:
    """Return requested fetchers (or all registered HTTP fetchers when `store_names` is None)."""
    if not store_names:
        return list(FETCHERS.values())

    selected: list[FlyerFetcher] = []
    unknown: list[str] = []
    for raw in store_names:
        key = raw.strip().lower().replace(" ", "_")
        fetcher = FETCHERS.get(key)
        if fetcher is None:
            unknown.append(raw)
        else:
            selected.append(fetcher)
    if unknown:
        available = ", ".join(sorted(FETCHERS))
        raise ValueError(f"Unknown store(s): {', '.join(unknown)}. Available: {available}")
    return selected
