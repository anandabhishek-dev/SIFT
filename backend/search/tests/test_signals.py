"""Unit tests for date extraction, version supersession, trust, and role signals."""

from __future__ import annotations

from datetime import date

from find_engine.enrichment import enrich_query, score_role_fit
from find_engine.models import SearchCandidate
from find_engine.signals.dates import extract_date_signal
from find_engine.signals.trust import score_trust_batch
from find_engine.signals.versions import analyze_versions


def test_date_extraction_never_fabricates_unknown_dates() -> None:
    cand = SearchCandidate(
        url="https://example.com/guide",
        title="Guide without a date",
        snippet="General overview with no timestamp.",
        provider="ddgs",
        provider_rank=1,
    )
    sig = extract_date_signal(cand, today=date(2026, 12, 26))
    assert sig.iso_date is None
    assert sig.freshness_status == "unknown"


def test_date_extraction_from_url_and_metadata() -> None:
    meta_cand = SearchCandidate(
        url="https://example.com/post",
        title="Post",
        published_date="2026-12-10",
        provider="tavily",
        provider_rank=1,
    )
    url_cand = SearchCandidate(
        url="https://example.com/blog/2023/04/15/old-post",
        title="Old Post",
        provider="ddgs",
        provider_rank=2,
    )

    sig_new = extract_date_signal(meta_cand, freshness="month", today=date(2026, 12, 26))
    sig_old = extract_date_signal(url_cand, freshness="month", today=date(2026, 12, 26))

    assert sig_new.iso_date == "2026-12-10"
    assert sig_new.freshness_status == "current"
    assert sig_old.iso_date == "2023-04-15"
    assert sig_old.freshness_status == "dated"
    assert sig_new.freshness_score > sig_old.freshness_score


def test_version_detection_marks_older_major_superseded_and_keeps_migration_guide() -> None:
    cands = [
        SearchCandidate(
            url="https://tailwindcss.com/docs/installation",
            title="Install Tailwind 4",
            snippet="Official Tailwind CSS v4 installation guide.",
            provider="tavily",
            provider_rank=1,
        ),
        SearchCandidate(
            url="https://blog.example.com/tailwind-setup",
            title="Tailwind setup in 5 steps",
            snippet="Run npx tailwindcss init for version 3.",
            provider="ddgs",
            provider_rank=2,
        ),
        SearchCandidate(
            url="https://tailwindcss.com/docs/upgrade-guide",
            title="Moving from Tailwind 3 to 4",
            snippet="Upgrade guide from v3 to v4.",
            provider="tavily",
            provider_rank=3,
        ),
    ]
    signals = analyze_versions("add tailwind to my app", cands)
    assert signals[0].is_superseded is False
    assert signals[1].is_superseded is True
    assert "v3" in (signals[1].reason or "")
    assert signals[2].is_superseded is False


def test_trust_rewards_official_docs_and_demotes_seo_spam() -> None:
    cands = [
        SearchCandidate(
            url="https://docs.python.org/3/library/asyncio.html",
            title="asyncio — Asynchronous I/O — Python documentation",
            snippet="Official reference with API rate limits of 100 requests/s.",
            provider="tavily",
            provider_rank=1,
        ),
        SearchCandidate(
            url="http://spam-lists.example.net/best-python",
            title="Top 10 Python Tools for 2026 — Ultimate Guide",
            snippet="Sponsored affiliate coupon code listicle for developers.",
            provider="ddgs",
            provider_rank=2,
        ),
    ]
    trust = score_trust_batch("python asyncio docs", cands)
    assert trust[0].score > trust[1].score
    assert any("official documentation" in r for r in trust[0].reasons)
    assert any("SEO listicle" in r for r in trust[1].reasons)


def test_role_enrichment_and_scoring_differ_by_role() -> None:
    assert "documentation" in enrich_query("Northwind Cloud", role="engineering").lower()
    sec_enriched = enrich_query("Northwind Cloud", role="security").lower()
    assert "security" in sec_enriched and "advisory" in sec_enriched
    assert "pricing" in enrich_query("Northwind Cloud", role="sales").lower()

    pricing_cand = SearchCandidate(
        url="https://northwind.example.com/pricing",
        title="Northwind Cloud Pricing & Enterprise Plans",
        snippet="Per seat enterprise tier with SLA and customer stories.",
        provider="tavily",
        provider_rank=1,
    )
    sales_score, _ = score_role_fit(pricing_cand, "sales")
    sec_score, _ = score_role_fit(pricing_cand, "security")
    assert sales_score > sec_score
