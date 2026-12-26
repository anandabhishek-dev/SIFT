"""Hybrid ranker combining BM25, FastEmbed cosine similarity, freshness, role, and trust."""

from __future__ import annotations

from datetime import date

from find_engine.enrichment import score_role_fit
from find_engine.models import FindResult, FreshnessStatus, SearchCandidate
from find_engine.ranking.bm25 import score_bm25
from find_engine.ranking.semantic import TextEmbedder, score_semantic
from find_engine.signals.dates import extract_date_signal
from find_engine.signals.trust import score_trust_batch
from find_engine.signals.versions import analyze_versions


def rank_candidates(
    query: str,
    enriched_query: str,
    candidates: list[SearchCandidate],
    *,
    role: str | None = None,
    freshness: str = "any",
    top_k: int = 3,
    embedder: TextEmbedder | None = None,
    today: date | None = None,
) -> list[FindResult]:
    """Score, sort, and explain candidate webpages for an AI agent."""
    if not candidates:
        return []

    bm25_scores = score_bm25(enriched_query, candidates)
    semantic_scores = score_semantic(enriched_query, candidates, embedder=embedder)
    trust_signals = score_trust_batch(query, candidates)
    version_signals = analyze_versions(query, candidates)

    tight_freshness = freshness.lower().strip() in {"day", "week", "month"}
    w_rel = 0.45 if tight_freshness else 0.52
    w_fresh = 0.27 if tight_freshness else 0.16
    w_trust = 0.18 if tight_freshness else 0.20
    w_role = 0.10 if tight_freshness else 0.12

    scored_rows: list[tuple[float, FindResult]] = []
    for idx, cand in enumerate(candidates):
        bm25 = bm25_scores[idx]
        sem = semantic_scores[idx]
        relevance = round(min(1.0, 0.40 * bm25 + 0.60 * sem), 4)

        date_sig = extract_date_signal(cand, freshness=freshness, today=today)
        trust_sig = trust_signals[idx]
        ver_sig = version_signals[idx]
        role_score, role_reasons = score_role_fit(cand, role)

        freshness_status: FreshnessStatus = (
            "superseded" if ver_sig.is_superseded else date_sig.freshness_status
        )
        superseded_penalty = 0.25 if ver_sig.is_superseded else 0.0

        combined = (
            w_rel * relevance
            + w_fresh * date_sig.freshness_score
            + w_trust * trust_sig.score
            + w_role * role_score
            - superseded_penalty
        )

        reason_parts: list[str] = [
            f"relevance {relevance:.2f} (BM25 {bm25:.2f}, semantic {sem:.2f})"
        ]
        reason_parts.extend(trust_sig.reasons[:2])
        if role_reasons:
            reason_parts.extend(role_reasons[:2])
        if date_sig.iso_date:
            reason_parts.append(f"dated {date_sig.iso_date} ({freshness_status})")
        if ver_sig.reason:
            reason_parts.append(f"outdated warning: {ver_sig.reason}")

        result = FindResult(
            url=cand.url,
            title=cand.title,
            description=cand.snippet,
            published_or_updated_date=date_sig.iso_date,
            trust_score=trust_sig.score,
            relevance_score=relevance,
            reason="; ".join(reason_parts),
            freshness_status=freshness_status,
            provider=cand.provider,
        )
        scored_rows.append((combined, result))

    scored_rows.sort(key=lambda pair: pair[0], reverse=True)
    return [row[1] for row in scored_rows[: max(1, top_k)]]
