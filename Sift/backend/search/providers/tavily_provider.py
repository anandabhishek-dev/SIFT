"""Tavily primary search provider."""

from __future__ import annotations

import os
import threading
from typing import Any

from backend.search.models import SearchCandidate
from backend.search.providers.base import ProviderError

_TIME_RANGE_MAP: dict[str, str] = {
    "day": "day",
    "week": "week",
    "month": "month",
    "year": "year",
}


class TavilyProvider:
    """Web search provider backed by the Tavily Search API."""

    name = "tavily"

    def __init__(self, api_key: str | None = None) -> None:
        self._local = threading.local()
        self._api_key = (
            api_key if api_key is not None else os.getenv("TAVILY_API_KEY", "")
        ).strip()

    def search(
        self,
        query: str,
        max_results: int = 15,
        freshness: str = "any",
    ) -> list[SearchCandidate]:
        if not self._api_key:
            raise ProviderError("TAVILY_API_KEY is not configured")

        try:
            from tavily import TavilyClient
        except ImportError as exc:
            raise ProviderError("tavily-python package is not installed") from exc

        # TavilyClient owns a requests session. Keep one per worker and
        # provider instance, isolated from all untrusted website downloads.
        client = getattr(self._local, "client", None)
        if client is None:
            client = self._local.client = TavilyClient(api_key=self._api_key)
        kwargs: dict[str, Any] = {
            "query": query,
            "max_results": max(1, min(max_results, 20)),
            "search_depth": "basic",
            "include_answer": False,
            "timeout": 6,
        }
        time_range = _TIME_RANGE_MAP.get(freshness.lower().strip())
        if time_range:
            kwargs["time_range"] = time_range

        try:
            payload = client.search(**kwargs)
        except Exception as exc:
            raise ProviderError(f"Tavily search failed: {exc}") from exc

        raw_results = payload.get("results") or []
        candidates: list[SearchCandidate] = []
        seen_urls: set[str] = set()
        for idx, item in enumerate(raw_results, start=1):
            url = (item.get("url") or "").strip()
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            candidates.append(
                SearchCandidate(
                    url=url,
                    title=(item.get("title") or url).strip(),
                    snippet=(item.get("content") or "").strip(),
                    published_date=item.get("published_date") or None,
                    provider=self.name,
                    provider_rank=idx,
                    provider_score=item.get("score"),
                )
            )
        return candidates
