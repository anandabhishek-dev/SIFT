"""Pydantic v2 data models for the FIND search engine."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

FreshnessFilter = Literal["day", "week", "month", "year", "any"]
FreshnessStatus = Literal["current", "dated", "superseded", "unknown"]


class SearchCandidate(BaseModel):
    """Raw search candidate normalized across search providers."""

    url: str
    title: str
    snippet: str = ""
    published_date: str | None = None
    provider: str
    provider_rank: int = Field(ge=1)
    provider_score: float | None = None


class FindResult(BaseModel):
    """Ranked, evidence-backed result returned by find()."""

    url: str
    title: str
    description: str = ""
    published_or_updated_date: str | None = None
    trust_score: float = Field(ge=0.0, le=1.0)
    relevance_score: float = Field(ge=0.0, le=1.0)
    reason: str
    freshness_status: FreshnessStatus = "unknown"
    provider: str = ""


class FindResponse(BaseModel):
    """Structured response envelope returned by find()."""

    query: str
    enriched_query: str
    role: str | None = None
    freshness: str = "any"
    provider_used: str
    fallback_used: bool = False
    results: list[FindResult] = Field(default_factory=list)
