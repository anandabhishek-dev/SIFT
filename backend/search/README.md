# `backend/search` — Agent-First `find()` Module

Implements `find(query, role, freshness)` for **Hack the Flame 2.0**:
- **Primary search:** Tavily (`TAVILY_API_KEY`), with automatic fallback to DuckDuckGo (`ddgs`).
- **Hybrid relevance:** `rank-bm25` lexical matching + local `fastembed` (`BAAI/bge-small-en-v1.5`) cosine similarity.
- **Signals:** Role-based query enrichment & role-fit scoring, verifiable publication/update date extraction, version supersession checks, and explainable trust scoring.

## Quick Start

```bash
cd backend/search
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env   # add TAVILY_API_KEY=...
```

```python
from find_engine import find

resp = find("Tailwind setup", role="engineering", freshness="month")
for r in resp.results:
    print(r.title, r.url, r.relevance_score, r.trust_score, r.freshness_status)
    print("  Date:", r.published_or_updated_date)
    print("  Reason:", r.reason)
```

## Run Tests

```bash
# Offline unit tests
pytest

# Live end-to-end test (hits Tavily if TAVILY_API_KEY is set, otherwise DDGS, and downloads FastEmbed model on first run)
RUN_LIVE_TESTS=1 pytest -s
```
