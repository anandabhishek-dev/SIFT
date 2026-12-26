"""DuckDuckGo (DDGS) fallback search provider."""

from __future__ import annotations

from find_engine.models import SearchCandidate
from find_engine.providers.base import ProviderError

_TIMELIMIT_MAP: dict[str, str] = {
    "day": "d",
    "week": "w",
    "month": "m",
    "year": "y",
}


class DDGSProvider:
    """Zero-key fallback search provider using ddgs."""

    name = "ddgs"

    def search(
        self,
        query: str,
        max_results: int = 15,
        freshness: str = "any",
    ) -> list[SearchCandidate]:
        try:
            from ddgs import DDGS
        except ImportError as exc:
            raise ProviderError("ddgs package is not installed") from exc

        timelimit = _TIMELIMIT_MAP.get(freshness.lower().strip())
        try:
            with DDGS() as ddgs:
                raw_results = list(
                    ddgs.text(
                        query,
                        max_results=max(1, min(max_results, 25)),
                        timelimit=timelimit,
                    )
                )
        except Exception as exc:
            raise ProviderError(f"DDGS search failed: {exc}") from exc

        candidates: list[SearchCandidate] = []
        seen_urls: set[str] = set()
        for idx, item in enumerate(raw_results, start=1):
            url = (item.get("href") or item.get("url") or "").strip()
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            candidates.append(
                SearchCandidate(
                    url=url,
                    title=(item.get("title") or url).strip(),
                    snippet=(item.get("body") or item.get("snippet") or "").strip(),
                    published_date=None,
                    provider=self.name,
                    provider_rank=idx,
                    provider_score=None,
                )
            )
        return candidates
