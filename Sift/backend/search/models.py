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
