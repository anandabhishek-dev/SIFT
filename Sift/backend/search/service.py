"""Retrieve multiple candidate sets, then rank only usable pages by their contents."""

import asyncio
import re
import time
from collections import Counter
from datetime import datetime, timezone
from urllib.parse import urlparse

from backend.engine.cache import TTL, digest, dump
from backend.engine.native import bm25, distance, iso
from backend.engine.sample import samples
from backend.inspector.fetch import Refused, canonical
from backend.inspector.parse import words

from .enrichment import ROLE_PROFILES, enrich_query
from .models import SearchCandidate
from .providers import FallbackSearchProvider

WINDOW = {"day": 1, "week": 7, "month": 31, "year": 365, "any": 365}
VERSION = re.compile(r"\bv(\d{1,3})(?:\.\d+)*\b", re.IGNORECASE)


# Exact hosts only. A matching URL in the title, path or query is not evidence.
DOC_HOSTS = {
    "python": "docs.python.org", "react": "react.dev",
    "tailwind": "tailwindcss.com", "tailwindcss": "tailwindcss.com",
    "nodejs": "nodejs.org", "django": "docs.djangoproject.com",
    "fastapi": "fastapi.tiangolo.com", "pandas": "pandas.pydata.org",
    "numpy": "numpy.org", "redis": "redis.io", "postgresql": "www.postgresql.org",
}
FAST_SECONDS = 0.75
PROBE_SECONDS = 1.8
GRACE_SECONDS = 2.0


def documentation_host(query, role):
    if role != "engineering":
        return None
    hosts = {DOC_HOSTS[w] for w in words(query) if w in DOC_HOSTS}
    return next(iter(hosts)) if len(hosts) == 1 else None


PY_PATH = re.compile(r"^/(?:release/)?([23](?:\.\d+){0,2})/(.+)$")


def python_topic(url):
    parsed = urlparse(url)
    if parsed.hostname != "docs.python.org":
        return None
    match = PY_PATH.match(parsed.path)
    return match.groups() if match else None


def python_target(query):
    match = re.search(r"\bpython\s*(?:version\s*)?v?([23](?:\.\d+){0,2})\b", query, re.I)
    if not match:
        match = re.search(r"\bv?([23]\.\d+(?:\.\d+)?)\b", query, re.I)
    return match[1] if match else "3"


def with_python_candidates(pool, query):
    # Probe the corresponding documentation page. Never rewrite returned evidence.
    target = python_target(query)
    prefix = "release/" + target if target.count(".") == 2 else target
    extra = {}
    seen = {c.url for c in pool}
    for candidate in pool:
        topic = python_topic(candidate.url)
        if not topic or not re.fullmatch(r"[\w./-]+\.html", topic[1]) or ".." in topic[1]:
            continue
        url = "https://docs.python.org/" + prefix + "/" + topic[1]
        if url not in seen:
            extra[url] = SearchCandidate(url=url, title="", provider="documentation",
                                         provider_rank=candidate.provider_rank)
        if len(extra) == 3:
            break
    return list(extra.values()) + pool


def ms(t):
    return round((time.perf_counter() - t) * 1000, 2)


def family(row):
    u = urlparse(row["final_url"])
    path = u.path.rstrip("/")
    v = VERSION.search(path)
    if v:
        return (u.hostname, VERSION.sub("v*", path)), int(v[1])
    v = VERSION.search(row["title"])
    if v:
        return (u.hostname, VERSION.sub("v*", row["title"].lower())), int(v[1])
    return None, None


def quantity(n, label):
    return f"{n} {label}" + ("s" if n != 1 else "")


def signals(m):
    score = 0.50
    evidence = []
    if m["code"]:
        score += 0.11
        evidence.append(quantity(m["code"], "code element"))
    if m["references"]:
        score += 0.13
        evidence.append(quantity(m["references"], "reference link"))
    if m["units"]:
        score += 0.10
        evidence.append(quantity(m["units"], "measurement"))
    if m["updated"] or m["published"]:
        score += 0.05
        evidence.append("dated metadata")
    if m["affiliate"]:
        score -= 0.40 * m["affiliate_ratio"]
        evidence.append(f"{m['affiliate']}/{m['links']} tracked or sponsored links")
    if m["headings"] >= 3 and m["repetition_ratio"] >= 0.6:
        score -= 0.22
        evidence.append("repeated short sections with referral links")
    return score, evidence


def rank(rows, query, role, freshness, semantic):
    if not rows:
        return [], "BM25"
    enriched = enrich_query(query, role)
    docs = [r["title"] + " " + r["preview"][:3200] for r in rows]
    lexical = bm25(query, docs)
    # Keep the full lexical window. Embed the title and the most on-topic
    # passage instead of padding every batch to the longest page introduction.
    terms = words(query)
    def focus(row):
        title = row["title"][:140]
        excerpt = row["preview"][:1200]
        if len(excerpt) > 480 and terms:
            windows = [excerpt[n:n+480] for n in (0, 360, 720)]
            excerpt = max(windows, key=lambda w: len(terms & words(w)))
        return title + " " + excerpt[:480]
    dense = semantic(enriched, [focus(r) for r in rows])
    q = words(query)
    official = documentation_host(query, role)
    python_docs = official == "docs.python.org"
    target = python_target(query) if python_docs else None
    profile = ROLE_PROFILES[role]
    now = datetime.now(timezone.utc).date()
    desired = VERSION.search(query)
    versions = {}
    for r in rows:
        family_id, v = family(r)
        if family_id:
            versions[family_id] = max(versions.get(family_id, 0), v)
    clusters = [{i} for i in range(len(rows))]
    for i, a in enumerate(rows):
        if a["metrics"]["word_count"] < 24:
            continue
        for j, b in enumerate(rows[:i]):
            if (
                b["metrics"]["word_count"] >= 24
                and distance(a["simhash_64"], b["simhash_64"]) <= 8
            ):
                group = clusters[i] | clusters[j]
                for k in group:
                    clusters[k] = group
    ranked = []
    for i, r in enumerate(rows):
        m = r["metrics"]
        title = r["title"] or urlparse(r["url"]).hostname
        body = docs[i].lower()
        overlap = len(q & words(body)) / max(1, len(q))
        title_fit = len(q & words(title)) / max(1, len(q))
        lexical_score = (
            0.45 * lexical[i] / (max(lexical) or 1) + 0.30 * overlap + 0.25 * title_fit
        )
        if q and not overlap and (not dense or dense[i] < 0.66):
            continue
        relevance = (
            lexical_score
            if not dense
            else 0.55 * lexical_score + 0.45 * max(0, min(1, dense[i]))
        )
        hits = [
            k
            for k in profile.content_keywords
            if re.search(r"\b" + re.escape(k) + r"s?\b", body)
        ]
        path = urlparse(r["final_url"]).path.lower()
        path_match = next((k for k in profile.preferred_path_tokens if k in path), None)
        role_score = min(1, (0.48 if path_match else 0) + 0.24 * len(hits))
        trust, evidence = signals(m)
        primary = bool(official and urlparse(r["final_url"]).hostname == official
                       and overlap >= 0.5 and not m["affiliate"])
        if primary:
            trust += 0.18
            evidence.append(f"Project documentation host {official}")
        warnings = list(r["warnings"])
        if len(clusters[i]) > 1:
            warnings.append("simhash_near_duplicate")
            trust -= 0.19 if len(clusters[i]) >= 3 else 0.08
            evidence.append(f"{len(clusters[i])} similar pages (SimHash)")
        if m["affiliate_ratio"] > 0.45 and m["affiliate"] >= 2:
            warnings.append("high_referral_ratio")
        trust_known = bool(evidence)
        trust = round(max(0, min(1, trust)), 3)
        stamp = source = None
        for date_key, stamp1 in (
            ("modified", r["updated"]),
            ("published", r["published"]),
            ("provider", iso(r.get("provider_date"))),
        ):
            if stamp1 and stamp1 <= now.isoformat():
                stamp, source = stamp1, date_key
                break
        age = (now - datetime.fromisoformat(stamp).date()).days if stamp else None
        if freshness != "any" and (age is None or age >= WINDOW[freshness]):
            continue
        status = (
            "unknown"
            if age is None
            else ("current" if age < WINDOW[freshness] else "dated")
        )
        recency = (
            0.30
            if age is None
            else 1 / (1 + age / (90 if freshness == "any" else WINDOW[freshness]))
        )
        fam, version = family(r)
        version_weight = 0
        if fam and version < versions[fam]:
            status = "superseded"
            warnings.append("newer_version_same_source")
            evidence.append(f"v{versions[fam]} found at the same source")
            version_weight = -0.52
        if desired and fam:
            version_weight = 0.40 if int(desired[1]) == version else -0.5
        score = (
            0.43 * relevance
            + 0.28 * role_score
            + 0.19 * trust
            + 0.10 * recency
            + (0.15 if primary else 0)
            + version_weight
        )
        topic = python_topic(r["final_url"]) if python_docs else None
        if topic:
            edition, section = topic
            if edition == target:
                score += 0.18
                evidence.append(f"Python /{edition}/ documentation")
            else:
                score -= 0.16
                warnings.append("version_specific_documentation")
                evidence.append(f"Version-specific Python {edition} page")
        if trust < 0.26:
            score -= 0.25
        why = []
        if hits:
            why.append(
                f"{role.capitalize()} match for "
                + ", ".join(
                    v.upper()
                    if v in ("api", "cli", "cve", "sdk", "soc 2", "sla")
                    else v
                    for v in hits[:3]
                )
            )
        elif path_match:
            why.append(f"{role.capitalize()} path {path_match}")
        else:
            why.append("Matches the search terms")
        if evidence:
            why.append(" · ".join(evidence))
        if r["changed"]:
            warnings.append("content_changed")
        ranked.append(
            (
                score,
                min(clusters[i]),
                {
                    "url": r["url"],
                    "title": title,
                    "published_or_updated_date": stamp,
                    "date_source": source,
                    "freshness_status": status,
                    "trust_score": trust if trust_known else None,
                    "relevance_score": round(min(1, relevance), 3),
                    "reason": ". ".join(why),
                    "warnings": warnings,
                    "provider": r["provider"],
                    "simhash_64": r["simhash_64"],
                    "similar_pages": len(clusters[i]) - 1,
                },
            )
        )
    selected = []
    taken = set()
    # Suppress alternate editions only if the requested or default page
    # actually survived content checks, relevance and the date filter.
    preferred = set()
    if python_docs:
        for _, _, item in ranked:
            topic = python_topic(item["url"])
            if topic and topic[0] == target:
                preferred.add(topic[1])
    for _, cluster, item in sorted(ranked, key=lambda z: -z[0]):
        topic = python_topic(item["url"]) if python_docs else None
        if topic and topic[1] in preferred and topic[0] != target:
            continue
        if cluster in taken:
            continue
        taken.add(cluster)
        selected.append(item)
        if len(selected) == 3:
            break
    return selected, "BM25 + BGE" if dense else "BM25"


class Search:
    def __init__(self, pages, semantic, provider=None):
        self.pages = pages
        self.store = pages.store
        self.semantic = semantic
        self.provider = provider or FallbackSearchProvider()

    async def discover(self, query, role, freshness, mode):
        if mode == "sample":
            return (
                [
                    SearchCandidate(
                        url=url, title="", provider="sample", provider_rank=i + 1
                    )
                    for i, url in enumerate(samples)
                ],
                False,
                0,
            )
        enriched = enrich_query(query, role)
        second = (
            query
            + " "
            + {
                "sales": "cost per seat",
                "engineering": "official changelog latest version",
                "security": "security incident disclosure",
            }[role]
        )
        host = documentation_host(query, role)
        if host:
            second = f"site:{host} {query}"
        variants = list(dict.fromkeys([enriched, query, second]))

        async def run(q):
            return await asyncio.wait_for(
                asyncio.to_thread(self.provider.search, q, 6, freshness), 14
            )

        batch = await asyncio.gather(
            *(run(q) for q in variants), return_exceptions=True
        )
        valid = [item for item in batch if not isinstance(item, BaseException)]
        if not valid:
            raise Refused("providers_unavailable")
        pool = {}
        for i in range(6):
            for results, _, _ in valid:
                if i >= len(results):
                    continue
                r = results[i]
                try:
                    url = canonical(r.url)
                except Refused:
                    continue
                if url not in samples:
                    pool.setdefault(url, r.model_copy(update={"url": url}))
        candidates = list(pool.values())
        if host == "docs.python.org":
            candidates = with_python_candidates(candidates, query)
        return candidates, any(v[2] for v in valid), len(batch) - len(valid)

    async def find(self, query, role, freshness, mode="live", refresh=False):
        start = time.perf_counter()
        store = self.store
        ttl = TTL[freshness]
        today = datetime.now(timezone.utc).date().isoformat()
        keytext = dump(
            [
                "find-part2.2",
                query,
                role,
                freshness,
                mode,
                today,
                bool(getattr(self.semantic, "model", None)),
            ]
        )

        def key():
            return digest(store.epoch() + keytext)

        if not refresh:
            hit, tier = await store.get(key())
            if hit:
                return {
                    **hit,
                    "trace": {
                        "tier": tier,
                        "elapsed_ms": ms(start),
                        "steps": [{"label": "Read cached results", "ms": ms(start)}],
                    },
                }
        pool, fallback, errors = await self.discover(query, role, freshness, mode)
        steps = [
            {
                "label": "Load sample sources"
                if mode == "sample"
                else "Search providers",
                "ms": ms(start),
            }
        ]
        t = time.perf_counter()
        counts = Counter()
        tiers = Counter()

        async def probe(candidate):
            try:
                r, layer = await self.pages.load(candidate.url, ttl, refresh)
                tiers[layer] += 1
                if r["status"] != "ok":
                    counts[r["status"]] += 1
                    return
                r["preview"] = store.query_preview(r, query)
                return dict(
                    r,
                    provider=candidate.provider,
                    provider_date=candidate.published_date,
                )
            except Refused as exc:
                counts[str(exc)] += 1

        # Preserve provider order for ties, even when requests finish out of order.
        host = documentation_host(query, role)
        if host:
            pool.sort(key=lambda c: urlparse(c.url).hostname != host)
        jobs = [asyncio.create_task(probe(c)) for c in pool]
        rank_ms = 0
        results = None
        try:
            pending = set(jobs)
            def completed_rows():
                return [j.result() for j in jobs if j not in pending and j.result()]

            # Use absolute deadlines so speculative scoring never adds a full
            # second waiting period. Refresh and strict windows skip fast exit.
            deadlines = [PROBE_SECONDS, PROBE_SECONDS + GRACE_SECONDS]
            if mode == "sample":
                deadlines = [None]
            elif not refresh and freshness == "any" and len(pool) >= 6:
                deadlines.insert(0, min(FAST_SECONDS, PROBE_SECONDS))
            rows = []
            for index, deadline in enumerate(deadlines):
                if pending:
                    wait = None if deadline is None else max(0, t + deadline - time.perf_counter())
                    _, pending = await asyncio.wait(pending, timeout=wait)
                rows = completed_rows()
                if not pending or index == len(deadlines) - 1:
                    break
                waiting_primary = host and any(
                    j in pending and urlparse(c.url).hostname == host
                    for j, c in zip(jobs, pool)
                )
                if waiting_primary or len(rows) < 3:
                    continue
                early = deadline < PROBE_SECONDS
                if early and (len(rows) < 5 or any(j in pending for j in jobs[:3])):
                    continue
                started = time.perf_counter()
                ranked, model = await asyncio.to_thread(
                    rank, rows, query, role, freshness, self.semantic
                )
                rank_ms += ms(started)
                if len(ranked) < 3:
                    continue
                if early and (ranked[0]["relevance_score"] < 0.45 or
                              ranked[0]["freshness_status"] == "superseded"):
                    continue
                # Include late arrivals from the scoring interval if they
                # produced additional usable pages. Reuse the vector cache.
                pending = {j for j in jobs if not j.done()}
                latest = completed_rows()
                if len(latest) == len(rows):
                    results = ranked
                rows = latest
                break
            if pending:
                counts["probe_budget"] = len(pending)
        finally:
            for job in jobs:
                if not job.done():
                    job.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
        steps.append({"label": "Check page contents", "ms": round(max(0, ms(t)-rank_ms), 2)})
        if results is None:
            started = time.perf_counter()
            results, model = await asyncio.to_thread(
                rank, rows, query, role, freshness, self.semantic
            )
            rank_ms += ms(started)
        steps.append({"label": "Rank & deduplicate", "ms": round(rank_ms, 2)})
        response = {
            "query": query,
            "role": role,
            "freshness": freshness,
            "mode": mode,
            "provider_used": ", ".join(sorted({c.provider for c in pool})) or None,
            "fallback_used": fallback,
            "ranker": model,
            "candidates": len(pool),
            "usable": len(rows),
            "filtered": dict(counts),
            "failed_queries": errors,
            "results": results,
        }
        if results and all(
            (store.page(r["url"]) or {}).get("content_sha256") == r["content_sha256"]
            for r in rows
        ):
            expiry = min(r["checked"] for r in rows) + ttl
            if counts["probe_budget"]:
                expiry = min(expiry, time.time() + 120)
            await store.put(key(), response, expiry)
        return {
            **response,
            "trace": {
                "tier": "Sample" if mode == "sample" else "L3",
                "elapsed_ms": ms(start),
                "steps": steps,
                "page_reads": dict(tiers),
            },
        }
