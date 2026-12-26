"""Main orchestrator exposing find(query, role, freshness)."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

from find_engine.enrichment import enrich_query
from find_engine.models import FindResponse
from find_engine.providers.router import FallbackSearchProvider
from find_engine.ranking.hybrid import rank_candidates
from find_engine.ranking.semantic import TextEmbedder

_ENV_LOADED = False


def _ensure_env_loaded() -> None:
    global _ENV_LOADED
    if _ENV_LOADED:
        return
    package_env = Path(__file__).resolve().parent.parent / ".env"
    if package_env.is_file():
        load_dotenv(package_env, override=False)
    else:
        load_dotenv(override=False)
    _ENV_LOADED = True


def find(
    query: str,
    role: str | None = None,
    freshness: str = "any",
    *,
    top_k: int = 3,
    pool_size: int | None = None,
    provider: FallbackSearchProvider | None = None,
    embedder: TextEmbedder | None = None,
    today: date | None = None,
) -> FindResponse:
    """Retrieve, score, and return verified, role- and freshness-aware results."""
    clean_query = query.strip()
    if not clean_query:
        raise ValueError("query must not be empty")

    _ensure_env_loaded()

    enriched = enrich_query(clean_query, role=role)
    candidate_pool = pool_size or int(os.getenv("FIND_CANDIDATE_POOL_SIZE", "15"))

    search_router = provider or FallbackSearchProvider()
    candidates, provider_used, fallback_used = search_router.search(
        query=enriched,
        max_results=candidate_pool,
        freshness=freshness,
    )

    ranked = rank_candidates(
        query=clean_query,
        enriched_query=enriched,
        candidates=candidates,
        role=role,
        freshness=freshness,
        top_k=top_k,
        embedder=embedder,
        today=today,
    )

    return FindResponse(
        query=clean_query,
        enriched_query=enriched,
        role=role,
        freshness=freshness,
        provider_used=provider_used,
        fallback_used=fallback_used,
        results=ranked,
    )
