"""Explainable trust scoring based on verifiable domain and content signals."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from urllib.parse import urlparse

from find_engine.models import SearchCandidate

_HIGH_AUTHORITY_DOMAINS = (
    "arxiv.org",
    "github.com",
    "nvd.nist.gov",
    "cve.org",
    "cisa.gov",
    "ietf.org",
    "w3.org",
    "python.org",
    "developer.mozilla.org",
)

_SEO_LISTICLE_RE = re.compile(
    r"\b(?:top\s+\d+|best\s+\d+|\d+\s+best|ultimate\s+guide|tools\s+for\s+20\d\d)\b",
    re.IGNORECASE,
)

_AFFILIATE_HINT_RE = re.compile(
    r"\b(?:affiliate|sponsored|promo\s+code|coupon|discount\s+code|commission)\b",
    re.IGNORECASE,
)

_QUERY_STOPWORDS = {
    "the",
    "a",
    "an",
    "to",
    "for",
    "of",
    "in",
    "on",
    "with",
    "and",
    "or",
    "how",
    "what",
    "is",
    "are",
    "my",
    "best",
    "latest",
    "api",
    "docs",
}


@dataclass(frozen=True)
class TrustSignal:
    """Computed trust score and the exact signals that produced it."""

    score: float
    reasons: tuple[str, ...]


def _extract_entity_tokens(query: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9]{3,}", query.lower())
    return [t for t in tokens if t not in _QUERY_STOPWORDS]


def score_trust_batch(
    query: str,
    candidates: list[SearchCandidate],
) -> list[TrustSignal]:
    """Compute explainable trust scores across a candidate pool."""
    entity_tokens = _extract_entity_tokens(query)
    snippet_counts = Counter(
        " ".join(c.snippet.lower().split())[:120]
        for c in candidates
        if len(c.snippet.strip()) >= 30
    )

    results: list[TrustSignal] = []
    for cand in candidates:
        parsed = urlparse(cand.url)
        scheme = parsed.scheme.lower()
        host = parsed.netloc.lower()
        path = parsed.path.lower()
        title_snippet = f"{cand.title} {cand.snippet}"

        score = 0.50
        reasons: list[str] = []

        if scheme == "https":
            score += 0.10
        else:
            score -= 0.10
            reasons.append("non-HTTPS URL")

        if host.endswith((".gov", ".edu")) or any(dom in host for dom in _HIGH_AUTHORITY_DOMAINS):
            score += 0.20
            reasons.append(f"high-authority source ({host})")

        if host.startswith(("docs.", "developer.", "api.")) or any(
            seg in path for seg in ("/docs", "/documentation", "/reference", "/api")
        ):
            score += 0.12
            reasons.append("official documentation structure")

        # First-party domain match with entity in query
        host_label = host.replace("www.", "").split(".")[0]
        if any(tok in host_label or host_label in tok for tok in entity_tokens if len(tok) >= 4):
            score += 0.15
            reasons.append(f"first-party domain match ({host})")

        # Specific evidence signals (numbers, concrete code/CLI, or version references)
        if re.search(r"\b\d+(?:\.\d+)?\s*(?:ms|s|%|gb|mb|tb|req|requests|tokens|seats)\b", title_snippet, re.I):
            score += 0.06
            reasons.append("contains concrete quantitative details")

        # Spam / SEO listicle heuristics
        if _SEO_LISTICLE_RE.search(cand.title):
            score -= 0.22
            reasons.append("SEO listicle title pattern")

        if _AFFILIATE_HINT_RE.search(title_snippet):
            score -= 0.15
            reasons.append("affiliate/promotional indicator")

        norm_prefix = " ".join(cand.snippet.lower().split())[:120]
        if norm_prefix and snippet_counts[norm_prefix] > 1:
            score -= 0.15
            reasons.append("duplicated snippet across multiple sites")

        if not reasons:
            reasons.append("standard web source")

        clamped = round(max(0.05, min(0.99, score)), 4)
        results.append(TrustSignal(score=clamped, reasons=tuple(reasons)))

    return results
