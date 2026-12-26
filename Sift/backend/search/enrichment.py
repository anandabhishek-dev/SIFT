"""Role-based query enrichment and role-fit scoring."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RoleProfile:
    """Deterministic query expansion and domain/path affinity for an agent role."""

    name: str
    query_terms: tuple[str, ...]
    preferred_path_tokens: tuple[str, ...]
    preferred_domains: tuple[str, ...]
    content_keywords: tuple[str, ...]


ROLE_PROFILES: dict[str, RoleProfile] = {
    "general": RoleProfile("general", (), (), (), ()),
    "engineering": RoleProfile(
        name="engineering",
        query_terms=("documentation", "API", "reference"),
        preferred_path_tokens=(
            "/docs",
            "/doc",
            "/api",
            "/reference",
            "/sdk",
            "/guide",
            "/changelog",
        ),
        preferred_domains=(
            "github.com",
            "readthedocs.io",
            "readthedocs.org",
            "developer.",
            "docs.",
        ),
        content_keywords=(
            "api",
            "rate limit",
            "endpoint",
            "sdk",
            "install",
            "cli",
            "schema",
            "version",
        ),
    ),
    "security": RoleProfile(
        name="security",
        query_terms=("security", "advisory", "CVE"),
        preferred_path_tokens=(
            "/security",
            "/trust",
            "/advisories",
            "/cve",
            "/compliance",
            "/soc2",
        ),
        preferred_domains=(
            "nvd.nist.gov",
            "cve.org",
            "github.com",
            "cisa.gov",
            "trust.",
        ),
        content_keywords=(
            "cve",
            "vulnerability",
            "breach",
            "advisory",
            "soc 2",
            "soc2",
            "encryption",
            "audit",
        ),
    ),
    "sales": RoleProfile(
        name="sales",
        query_terms=("pricing", "plans", "enterprise"),
        preferred_path_tokens=(
            "/pricing",
            "/plans",
            "/enterprise",
            "/customers",
            "/case-studies",
            "/about",
        ),
        preferred_domains=(),
        content_keywords=(
            "pricing",
            "per seat",
            "plan",
            "enterprise",
            "tier",
            "customers",
            "headcount",
            "sla",
        ),
    ),
    "research": RoleProfile(
        name="research",
        query_terms=("study", "benchmark", "paper"),
        preferred_path_tokens=("/abs/", "/pdf/", "/paper", "/research", "/blog/"),
        preferred_domains=(
            "arxiv.org",
            "scholar.google",
            "acm.org",
            "ieee.org",
            "openreview.net",
        ),
        content_keywords=(
            "benchmark",
            "study",
            "methodology",
            "dataset",
            "evaluation",
            "empirical",
        ),
    ),
    "finance": RoleProfile(
        name="finance",
        query_terms=("pricing", "cost", "billing", "TCO"),
        preferred_path_tokens=("/pricing", "/plans", "/billing", "/cost", "/rates"),
        preferred_domains=(),
        content_keywords=(
            "pricing",
            "cost",
            "billing",
            "budget",
            "fee",
            "free tier",
            "paid plan",
            "per month",
            "per million",
            "invoice",
            "outlay",
            "roi",
            "$",
        ),
    ),
    "legal": RoleProfile(
        name="legal",
        query_terms=("compliance", "regulation", "permit", "requirements"),
        preferred_path_tokens=("/legal", "/compliance", "/terms", "/privacy", "/ordinance", "/statute"),
        preferred_domains=(),
        content_keywords=(
            "regulation",
            "compliance",
            "permit",
            "license",
            "statute",
            "ordinance",
            "inspection",
            "code",
            "liability",
            "requirement",
            "gdpr",
            "hipaa",
        ),
    ),
    "operations": RoleProfile(
        name="operations",
        query_terms=("equipment", "operations", "workflow", "setup"),
        preferred_path_tokens=("/guide", "/setup", "/operations", "/hardware", "/equipment"),
        preferred_domains=(),
        content_keywords=(
            "equipment",
            "workflow",
            "operations",
            "setup",
            "commercial",
            "appliances",
            "tools",
            "kitchen",
            "truck",
            "trailer",
            "service",
        ),
    ),
    "consumer": RoleProfile(
        name="consumer",
        query_terms=("portable", "compact", "rv", "home"),
        preferred_path_tokens=(),
        preferred_domains=(),
        content_keywords=(
            "portable",
            "compact",
            "rv",
            "motor home",
            "camper",
            "travel",
            "home",
            "outdoor",
        ),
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
    "financial": "finance",
    "cfo": "finance",
    "accounting": "finance",
    "accountant": "finance",
    "procurement": "finance",
    "budget": "finance",
    "compliance": "legal",
    "regulatory": "legal",
    "regulator": "legal",
    "inspector": "legal",
    "health_inspector": "legal",
    "auditor": "legal",
    "ops": "operations",
    "operator": "operations",
    "chef": "operations",
    "culinary": "operations",
    "entrepreneur": "operations",
    "owner": "operations",
    "rv": "consumer",
    "camper": "consumer",
    "traveler": "consumer",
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
