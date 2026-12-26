"""Tests for BM25, semantic cosine similarity, hybrid ranking, and find()."""

from __future__ import annotations

import os
from datetime import date

import numpy as np
import pytest

from find_engine import find
from find_engine.models import SearchCandidate
from find_engine.ranking.bm25 import score_bm25, tokenize
from find_engine.ranking.hybrid import rank_candidates


class _KeywordVectorEmbedder:
    """Deterministic lightweight embedder for offline unit tests."""

    _VOCAB = (
        "tailwind",
        "install",
        "v4",
        "v3",
        "security",
        "cve",
        "breach",
        "pricing",
        "plans",
        "api",
        "rate",
        "limits",
        "docs",
    )

    def embed(self, texts: list[str]) -> list[np.ndarray]:
        vectors: list[np.ndarray] = []
        for text in texts:
            lowered = text.lower()
            vec = np.array([1.0 if tok in lowered else 0.0 for tok in self._VOCAB], dtype=np.float32)
            vectors.append(vec)
        return vectors


class _FakeRouter:
    def __init__(self, candidates: list[SearchCandidate]) -> None:
        self._candidates = candidates

    def search(
        self,
        query: str,
        max_results: int = 15,
        freshness: str = "any",
    ) -> tuple[list[SearchCandidate], str, bool]:
        return self._candidates[:max_results], "tavily", False


def test_bm25_preserves_version_tokens_and_ranks_exact_match_highest() -> None:
    assert "3.14" in tokenize("Python 3.14 release")
    cands = [
        SearchCandidate(
            url="https://blog.example.com/intro",
            title="General Web Styling",
            snippet="CSS framework tips.",
            provider="ddgs",
            provider_rank=1,
        ),
        SearchCandidate(
            url="https://tailwindcss.com/docs/installation",
            title="Install Tailwind 4",
            snippet="Official Tailwind 4 installation docs.",
            provider="tavily",
            provider_rank=2,
        ),
    ]
    scores = score_bm25("install tailwind 4 docs", cands)
    assert scores[1] > scores[0]


def test_hybrid_ranking_prefers_current_official_docs_over_outdated_spam() -> None:
    cands = [
        SearchCandidate(
            url="http://lists.example.com/2023/01/tailwind",
            title="Top 10 Tailwind 3 Setup Tricks",
            snippet="Affiliate guide for version 3 using npx tailwindcss init.",
            published_date="2023-01-10",
            provider="ddgs",
            provider_rank=1,
        ),
        SearchCandidate(
            url="https://tailwindcss.com/docs/installation",
            title="Install Tailwind 4 — Official Docs",
            snippet="Install Tailwind 4 in minutes with Vite.",
            published_date="2026-12-01",
            provider="tavily",
            provider_rank=2,
        ),
    ]
    results = rank_candidates(
        query="install tailwind",
        enriched_query="install tailwind documentation",
        candidates=cands,
        role="engineering",
        freshness="month",
        top_k=2,
        embedder=_KeywordVectorEmbedder(),
        today=date(2026, 12, 26),
    )
    assert results[0].url == "https://tailwindcss.com/docs/installation"
    assert results[0].freshness_status == "current"
    assert results[1].freshness_status == "superseded"
    assert "outdated warning" in results[1].reason


def test_find_produces_different_top_result_per_role() -> None:
    pool = [
        SearchCandidate(
            url="https://northwind.example.com/pricing",
            title="Northwind Cloud Pricing Plans",
            snippet="Per seat enterprise pricing and plans.",
            published_date="2026-11-20",
            provider="tavily",
            provider_rank=1,
        ),
        SearchCandidate(
            url="https://northwind.example.com/security",
            title="Northwind Cloud Security & CVE Advisories",
            snippet="Security compliance, SOC 2, and past breach disclosures.",
            published_date="2026-11-20",
            provider="tavily",
            provider_rank=2,
        ),
        SearchCandidate(
            url="https://docs.northwind.example.com/api/rate-limits",
            title="Northwind Cloud API Rate Limits Docs",
            snippet="API rate limits: 100 requests per second.",
            published_date="2026-11-20",
            provider="tavily",
            provider_rank=3,
        ),
    ]
    router = _FakeRouter(pool)
    embedder = _KeywordVectorEmbedder()

    sales_resp = find(
        "Northwind Cloud",
        role="sales",
        freshness="month",
        top_k=3,
        provider=router,
        embedder=embedder,
        today=date(2026, 12, 26),
    )
    sec_resp = find(
        "Northwind Cloud",
        role="security",
        freshness="month",
        top_k=3,
        provider=router,
        embedder=embedder,
        today=date(2026, 12, 26),
    )
    eng_resp = find(
        "Northwind Cloud",
        role="engineering",
        freshness="month",
        top_k=3,
        provider=router,
        embedder=embedder,
        today=date(2026, 12, 26),
    )

    assert sales_resp.results[0].url.endswith("/pricing")
    assert sec_resp.results[0].url.endswith("/security")
    assert eng_resp.results[0].url.endswith("/rate-limits")


@pytest.mark.skipif(os.getenv("RUN_LIVE_TESTS") != "1", reason="Set RUN_LIVE_TESTS=1 for live search")
def test_live_find_smoke() -> None:
    resp = find("Python 3.14 release notes", role="engineering", freshness="year", top_k=3)
    assert len(resp.results) > 0
    for item in resp.results:
        assert item.url.startswith("http")
        assert item.title
        assert 0.0 <= item.trust_score <= 1.0
        assert 0.0 <= item.relevance_score <= 1.0
        assert item.reason
