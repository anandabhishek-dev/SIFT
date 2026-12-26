"""Evidence-based version detection and superseded source marking."""

from __future__ import annotations

import re
from dataclasses import dataclass

from find_engine.models import SearchCandidate

# Matches patterns like "v4", "v3.2", "version 4", "Tailwind 4", "Python 3.14"
_EXPLICIT_VERSION_RE = re.compile(
    r"\b(?:v|version\s+)(\d{1,2}(?:\.\d{1,2})?)\b",
    re.IGNORECASE,
)
_PRODUCT_VERSION_RE = re.compile(
    r"\b([a-z][a-z0-9_-]{2,20})\s+(?:v)?(\d{1,2}(?:\.\d{1,2})?)\b",
    re.IGNORECASE,
)
_DEPRECATION_RE = re.compile(
    r"\b(deprecated|legacy docs|archived|end[- ]of[- ]life|eol|no longer maintained)\b",
    re.IGNORECASE,
)

_STOP_PREFIXES = {
    "top",
    "best",
    "step",
    "steps",
    "page",
    "part",
    "phase",
    "year",
    "years",
    "days",
    "day",
    "months",
    "month",
    "minutes",
    "hours",
    "top10",
    "in",
    "for",
    "the",
    "and",
    "from",
    "to",
    "over",
    "under",
}


@dataclass(frozen=True)
class VersionSignal:
    """Version evidence for a candidate."""

    detected_versions: tuple[str, ...]
    is_superseded: bool
    reason: str | None = None


def _parse_major(ver: str) -> int:
    return int(ver.split(".", 1)[0])


def _extract_versions(text: str) -> list[str]:
    found: list[str] = []
    for match in _EXPLICIT_VERSION_RE.finditer(text):
        val = match.group(1)
        if not (2000 <= _parse_major(val) <= 2039):
            found.append(val)
    for match in _PRODUCT_VERSION_RE.finditer(text):
        prefix = match.group(1).lower()
        val = match.group(2)
        if prefix in _STOP_PREFIXES:
            continue
        major = _parse_major(val)
        if 1 <= major <= 99:
            found.append(val)
    # Preserve order while deduplicating
    return list(dict.fromkeys(found))


def analyze_versions(
    query: str,
    candidates: list[SearchCandidate],
) -> list[VersionSignal]:
    """Detect superseded candidates when query or peer results evidence a newer version."""
    query_versions = _extract_versions(query)
    query_max_major = max((_parse_major(v) for v in query_versions), default=None)

    candidate_versions: list[list[str]] = []
    all_majors: list[int] = []
    for cand in candidates:
        text = f"{cand.title} {cand.url} {cand.snippet}"
        vers = _extract_versions(text)
        candidate_versions.append(vers)
        # Only use peer major versions <= 30 to avoid arbitrary IDs inflating max
        for v in vers:
            maj = _parse_major(v)
            if 1 <= maj <= 30:
                all_majors.append(maj)

    peer_max_major = max(all_majors) if all_majors else None
    target_major = query_max_major if query_max_major is not None else peer_max_major

    signals: list[VersionSignal] = []
    for cand, vers in zip(candidates, candidate_versions):
        text = f"{cand.title} {cand.snippet}"
        if _DEPRECATION_RE.search(text):
            signals.append(
                VersionSignal(
                    detected_versions=tuple(vers),
                    is_superseded=True,
                    reason="explicit deprecation/legacy notice in source",
                )
            )
            continue

        if target_major is not None and vers:
            cand_majors = [_parse_major(v) for v in vers if 1 <= _parse_major(v) <= 30]
            if cand_majors and max(cand_majors) < target_major:
                # Skip flagging migration guides (e.g., "moving from 3 to 4" contains both 3 and 4,
                # so max(cand_majors) == target_major and is not flagged).
                signals.append(
                    VersionSignal(
                        detected_versions=tuple(vers),
                        is_superseded=True,
                        reason=f"targets v{max(cand_majors)} while newer v{target_major} exists",
                    )
                )
                continue

        signals.append(
            VersionSignal(
                detected_versions=tuple(vers),
                is_superseded=False,
                reason=None,
            )
        )
    return signals
