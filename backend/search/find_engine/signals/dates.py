"""Evidence-based publication/update date extraction and freshness scoring."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from urllib.parse import urlparse

from dateutil import parser as date_parser

from find_engine.models import FreshnessStatus, SearchCandidate

_URL_YMD_RE = re.compile(r"/(20[0-3]\d)[/-](0?[1-9]|1[0-2])(?:[/-](0?[1-9]|[12]\d|3[01]))?(?:/|$|\b)")
_SNIPPET_DATE_RE = re.compile(
    r"(?:(?:updated|published|posted|modified|last updated|as of)\s*[:\-]?\s*)?"
    r"((?:20[0-3]\d)-(?:0?[1-9]|1[0-2])-(?:0?[1-9]|[12]\d|3[01])"
    r"|(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|"
    r"Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
    r"\s+\d{1,2},?\s+20[0-3]\d"
    r"|\d{1,2}\s+(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|"
    r"Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+20[0-3]\d)",
    re.IGNORECASE,
)

_HALF_LIFE_DAYS: dict[str, float] = {
    "day": 3.0,
    "week": 14.0,
    "month": 45.0,
    "year": 180.0,
    "any": 365.0,
}

_CURRENT_MAX_AGE_DAYS: dict[str, int] = {
    "day": 2,
    "week": 14,
    "month": 45,
    "year": 365,
    "any": 365,
}


@dataclass(frozen=True)
class DateSignal:
    """Extracted date and freshness scoring for a single candidate."""

    iso_date: str | None
    age_days: int | None
    source: str | None
    freshness_score: float
    freshness_status: FreshnessStatus


def _parse_safe_date(raw: str, today: date) -> date | None:
    try:
        dt = date_parser.parse(raw, fuzzy=False, default=datetime(today.year, 1, 1))
    except (ValueError, OverflowError, TypeError):
        return None
    parsed = dt.date()
    # Reject implausible future dates (> 7 days ahead) or pre-2000 artifacts
    if parsed.year < 2000 or (parsed - today).days > 7:
        return None
    return parsed


def extract_date_signal(
    candidate: SearchCandidate,
    freshness: str = "any",
    today: date | None = None,
) -> DateSignal:
    """Extract verifiable publication/update date without fabricating missing dates."""
    ref_today = today or datetime.now(timezone.utc).date()
    parsed_date: date | None = None
    source: str | None = None

    # 1. Provider metadata
    if candidate.published_date:
        parsed_date = _parse_safe_date(candidate.published_date.strip(), ref_today)
        if parsed_date is not None:
            source = "provider_metadata"

    # 2. URL path date (e.g. /2026/05/12/ or /2026-05/)
    if parsed_date is None:
        path = urlparse(candidate.url).path
        match = _URL_YMD_RE.search(path)
        if match:
            year = int(match.group(1))
            month = int(match.group(2))
            day = int(match.group(3) or 1)
            try:
                cand_date = date(year, month, day)
                if (cand_date - ref_today).days <= 7:
                    parsed_date = cand_date
                    source = "url_path"
            except ValueError:
                pass

    # 3. Explicit date inside title/snippet
    if parsed_date is None:
        text = f"{candidate.title} — {candidate.snippet}"
        match = _SNIPPET_DATE_RE.search(text)
        if match:
            parsed_date = _parse_safe_date(match.group(1), ref_today)
            if parsed_date is not None:
                source = "snippet_text"

    if parsed_date is None:
        return DateSignal(
            iso_date=None,
            age_days=None,
            source=None,
            freshness_score=0.45,
            freshness_status="unknown",
        )

    age_days = max(0, (ref_today - parsed_date).days)
    key = freshness.lower().strip()
    half_life = _HALF_LIFE_DAYS.get(key, 365.0)
    score = math.exp(-age_days / half_life)
    current_cutoff = _CURRENT_MAX_AGE_DAYS.get(key, 365)
    status: FreshnessStatus = "current" if age_days <= current_cutoff else "dated"

    return DateSignal(
        iso_date=parsed_date.isoformat(),
        age_days=age_days,
        source=source,
        freshness_score=round(score, 4),
        freshness_status=status,
    )
