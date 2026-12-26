"""Tests for search providers and primary-to-fallback routing."""

from __future__ import annotations

from find_engine.models import SearchCandidate
from find_engine.providers.base import ProviderError
from find_engine.providers.router import FallbackSearchProvider
from find_engine.providers.tavily_provider import TavilyProvider


class _FailingProvider:
    name = "tavily"

    def search(self, query: str, max_results: int = 15, freshness: str = "any") -> list[SearchCandidate]:
        raise ProviderError("simulated outage")


class _StubProvider:
    def __init__(self, name: str, items: list[SearchCandidate]) -> None:
        self.name = name
        self._items = items

    def search(self, query: str, max_results: int = 15, freshness: str = "any") -> list[SearchCandidate]:
        return self._items[:max_results]


def test_tavily_without_api_key_raises_provider_error(monkeypatch) -> None:
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    provider = TavilyProvider(api_key="")
    try:
        provider.search("python 3.14")
    except ProviderError as exc:
        assert "TAVILY_API_KEY" in str(exc)
    else:
        raise AssertionError("Expected ProviderError when TAVILY_API_KEY is empty")


def test_router_uses_primary_when_available() -> None:
    primary = _StubProvider(
        "tavily",
        [
            SearchCandidate(
                url="https://docs.python.org/3.14/",
                title="Python 3.14 Docs",
                snippet="Official documentation.",
                provider="tavily",
                provider_rank=1,
            )
        ],
    )
    fallback = _StubProvider("ddgs", [])
    router = FallbackSearchProvider(primary=primary, fallback=fallback)

    items, used, fell_back = router.search("python 3.14")
    assert used == "tavily"
    assert fell_back is False
    assert len(items) == 1


def test_router_falls_back_on_primary_error() -> None:
    fallback = _StubProvider(
        "ddgs",
        [
            SearchCandidate(
                url="https://example.org/fallback",
                title="Fallback Result",
                snippet="Returned from DDGS.",
                provider="ddgs",
                provider_rank=1,
            )
        ],
    )
    router = FallbackSearchProvider(primary=_FailingProvider(), fallback=fallback)

    items, used, fell_back = router.search("python 3.14")
    assert used == "ddgs"
    assert fell_back is True
    assert items[0].url == "https://example.org/fallback"
