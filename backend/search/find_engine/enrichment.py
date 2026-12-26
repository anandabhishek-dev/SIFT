"""Role-based query enrichment and role-fit scoring."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlparse

from find_engine.models import SearchCandidate


@dataclass(frozen=True)
class RoleProfile:
    """Deterministic query expansion and domain/path affinity for an agent role."""

    name: str
    query_terms: tuple[str, ...]
    preferred_path_tokens: tuple[str, ...]
    preferred_domains: tuple[str, ...]
    content_keywords: tuple[str, ...]


ROLE_PROFILES: dict[str, RoleProfile] = {
    "engineering": RoleProfile(
        name="engineering",
        query_terms=("documentation", "API", "reference"),
        preferred_path_tokens=("/docs", "/doc", "/api", "/reference", "/sdk", "/guide", "/changelog"),
        preferred_domains=("github.com", "readthedocs.io", "readthedocs.org", "developer.", "docs."),
        content_keywords=("api", "rate limit", "endpoint", "sdk", "install", "cli", "schema", "version"),
    ),
    "security": RoleProfile(
        name="security",
        query_terms=("security", "advisory", "CVE"),
        preferred_path_tokens=("/security", "/trust", "/advisories", "/cve", "/compliance", "/soc2"),
        preferred_domains=("nvd.nist.gov", "cve.org", "github.com", "cisa.gov", "trust."),
        content_keywords=("cve", "vulnerability", "breach", "advisory", "soc 2", "soc2", "encryption", "audit"),
    ),
    "sales": RoleProfile(
        name="sales",
        query_terms=("pricing", "plans", "enterprise"),
        preferred_path_tokens=("/pricing", "/plans", "/enterprise", "/customers", "/case-studies", "/about"),
        preferred_domains=(),
        content_keywords=("pricing", "per seat", "plan", "enterprise", "tier", "customers", "headcount", "sla"),
    ),
    "research": RoleProfile(
        name="research",
        query_terms=("study", "benchmark", "paper"),
        preferred_path_tokens=("/abs/", "/pdf/", "/paper", "/research", "/blog/"),
        preferred_domains=("arxiv.org", "scholar.google", "acm.org", "ieee.org", "openreview.net"),
        content_keywords=("benchmark", "study", "methodology", "dataset", "evaluation", "empirical"),
    ),
}

_ROLE_ALIASES: dict[str, str] = {
    "engineer": "engineering",
    "dev": "engineering",
    "developer": "engineering",
    "software": "engineering",
    "sec": "security",
    "infosec": "security",
    "appsec": "security",
    "gtm": "sales",
    "account": "sales",
    "analyst": "research",
    "science": "research",
}


def resolve_role(role: str | None) -> str | None:
    """Normalize a role string via known aliases while preserving custom roles."""
    if not role or not role.strip():
        return None
    normalized = role.strip().lower()
    return _ROLE_ALIASES.get(normalized, normalized)


def enrich_query(query: str, role: str | None = None) -> str:
    """Append concise, non-redundant role context terms when absent from the query."""
    clean_query = " ".join(query.strip().split())
    canonical = resolve_role(role)
    if not canonical:
        return clean_query

    lowered = clean_query.lower()
    profile = ROLE_PROFILES.get(canonical)
    if profile is None:
        if canonical not in lowered:
            return f"{clean_query} {canonical}"
        return clean_query

    additions: list[str] = []
    for term in profile.query_terms:
        if term.lower() not in lowered:
            additions.append(term)
        if len(additions) >= 2:
            break

    if not additions:
        return clean_query
    return f"{clean_query} {' '.join(additions)}"


def score_role_fit(candidate: SearchCandidate, role: str | None) -> tuple[float, list[str]]:
    """Score how well a candidate aligns with the requesting agent's role."""
    canonical = resolve_role(role)
    if not canonical:
        return 0.5, []

    parsed = urlparse(candidate.url)
    host = parsed.netloc.lower()
    path = parsed.path.lower()
    text = f"{candidate.title} {candidate.snippet}".lower()

    profile = ROLE_PROFILES.get(canonical)
    if profile is None:
        if re.search(rf"\b{re.escape(canonical)}\b", f"{host} {path} {text}"):
            return 0.75, [f"matches '{canonical}' role context"]
        return 0.45, []

    score = 0.35
    reasons: list[str] = []

    if any(dom in host for dom in profile.preferred_domains):
        score += 0.25
        reasons.append(f"domain aligns with {canonical} role")

    matched_paths = [p for p in profile.preferred_path_tokens if p in path]
    if matched_paths:
        score += 0.25
        reasons.append(f"URL path '{matched_paths[0]}' fits {canonical} intent")

    matched_kw = [kw for kw in profile.content_keywords if kw in text]
    if matched_kw:
        score += min(0.20, 0.08 * len(matched_kw))
        reasons.append(f"covers {canonical} terms ({', '.join(matched_kw[:2])})")

    return min(1.0, score), reasons
