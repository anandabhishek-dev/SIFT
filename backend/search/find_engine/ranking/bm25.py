"""BM25 lexical scoring over candidate titles, URLs, and snippets."""

from __future__ import annotations

import math
import re
from collections import Counter
from urllib.parse import urlparse

from rank_bm25 import BM25Okapi

from find_engine.models import SearchCandidate

# Keep version-like dotted tokens (e.g. 3.14) intact alongside alphanumeric words.
_TOKEN_RE = re.compile(r"[a-z0-9]+(?:\.[a-z0-9]+)*")


def tokenize(text: str) -> list[str]:
    """Tokenize text into lowercase lexical terms preserving dotted versions."""
    return _TOKEN_RE.findall(text.lower())


def _candidate_tokens(candidate: SearchCandidate) -> list[str]:
    parsed = urlparse(candidate.url)
    url_text = f"{parsed.netloc} {parsed.path}".replace("/", " ").replace("-", " ").replace("_", " ")
    # Weight title slightly higher by repeating title tokens once.
    combined = f"{candidate.title} {candidate.title} {url_text} {candidate.snippet}"
    return tokenize(combined)


def score_bm25(query: str, candidates: list[SearchCandidate]) -> list[float]:
    """Return normalized [0, 1] BM25 lexical relevance scores for candidates."""
    if not candidates:
        return []

    query_tokens = tokenize(query)
    if not query_tokens:
        return [0.0] * len(candidates)

    corpus = [_candidate_tokens(c) for c in candidates]
    if all(not doc for doc in corpus):
        return [0.0] * len(candidates)

    bm25 = BM25Okapi(corpus)
    # Standard RSJ IDF drops to <= 0 when a query term appears in >= 50% of a small
    # candidate pool; replace with Lucene's strictly-positive smoothed IDF.
    n_docs = len(corpus)
    doc_freq = Counter(term for doc in corpus for term in set(doc))
    bm25.idf = {
        term: math.log(1.0 + (n_docs - freq + 0.5) / (freq + 0.5))
        for term, freq in doc_freq.items()
    }
    raw_scores = [max(0.0, float(s)) for s in bm25.get_scores(query_tokens)]
    max_score = max(raw_scores, default=0.0)
    if max_score <= 0.0:
        return [0.0] * len(candidates)
    return [round(s / max_score, 4) for s in raw_scores]
