"""Base search provider interface and exceptions."""

from __future__ import annotations

from typing import Protocol

from backend.search.models import SearchCandidate


class ProviderError(RuntimeError):
    """Raised when a search provider cannot fulfill a query."""


class SearchProvider(Protocol):
    """Protocol implemented by all search backends."""

    name: str

    def search(
        self,
        query: str,
        max_results: int = 15,
        freshness: str = "any",
    ) -> list[SearchCandidate]:
        """Execute a web search and return normalized candidates."""
        ...
