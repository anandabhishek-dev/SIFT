"""Search provider router with primary-to-fallback handling."""

from __future__ import annotations

import logging

from find_engine.models import SearchCandidate
from find_engine.providers.base import ProviderError, SearchProvider
from find_engine.providers.ddgs_provider import DDGSProvider
from find_engine.providers.tavily_provider import TavilyProvider

logger = logging.getLogger(__name__)


class FallbackSearchProvider:
    """Queries the primary search provider and falls back cleanly on errors/empty."""

    def __init__(
        self,
        primary: SearchProvider | None = None,
        fallback: SearchProvider | None = None,
    ) -> None:
        self.primary = primary or TavilyProvider()
        self.fallback = fallback or DDGSProvider()

    def search(
        self,
        query: str,
        max_results: int = 15,
        freshness: str = "any",
    ) -> tuple[list[SearchCandidate], str, bool]:
        """Return (candidates, provider_used, fallback_used)."""
        try:
            candidates = self.primary.search(
                query=query,
                max_results=max_results,
                freshness=freshness,
            )
            if candidates:
                return candidates, self.primary.name, False
            logger.warning("Primary provider %s returned no results; falling back.", self.primary.name)
        except ProviderError as exc:
            logger.warning("Primary provider %s unavailable (%s); using fallback.", self.primary.name, exc)

        candidates = self.fallback.search(
            query=query,
            max_results=max_results,
            freshness=freshness,
        )
        return candidates, self.fallback.name, True
