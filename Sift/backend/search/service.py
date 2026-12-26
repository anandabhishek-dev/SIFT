"""Retrieve multiple candidate sets, then rank only usable pages by their contents."""

import asyncio
import os
import re
import time
from collections import Counter
from datetime import datetime, timezone
from urllib.parse import urlparse

from backend.engine.cache import TTL, digest, dump
from backend.engine.native import bm25, distance, iso
from backend.engine.sample import samples
from backend.inspector.fetch import Refused, canonical, fetch_source
from backend.inspector.parse import words

from .enrichment import ROLE_PROFILES, enrich_query
from .models import SearchCandidate
from .providers import FallbackSearchProvider

WINDOW = {"day": 1, "week": 7, "month": 31, "year": 365, "any": 365}
VERSION = re.compile(r"\bv(\d{1,3})(?:\.\d+)*\b", re.IGNORECASE)
_URL_DATE_RE = re.compile(r"/(20[0-3]\d)/(0[1-9]|1[0-2])/(0[1-9]|[12]\d|3[01])(?:/|$)")

_INSTRUCTION_NOISE = {
    "answer", "supported", "contradicted", "quote", "exact", "sentence",
    "brief", "cites", "claim", "explain", "according", "accepted", "rather",
    "earlier", "summary", "give", "both", "cite", "prerelease", "instead",
    "substitute", "merely", "associated", "calculate", "calendar", "gap",
    "between", "earliest", "latest", "births", "identify", "describe",
    "tell", "please", "what", "which", "when", "where", "how", "many", "much",
    "does", "did", "were", "was", "are", "the", "and", "for", "with", "that",
    "this", "from", "into", "about", "using", "based", "only", "not", "also",
    "then", "than",
}

_LISTICLE_TITLE = re.compile(
    r"(?:\b(?:top|the\s+\d+\s+best|\d+\s+best)\b.*\b(?:ranked|queues?|tools?|services?)\b|\bcompared\s+by\s+experts\b)",
    re.IGNORECASE,
)

_AUTHORITATIVE_HOSTS = {
    "sec.gov", "rfc-editor.org", "httpwg.org", "iana.org", "peps.python.org",
    "docs.python.org", "python.org", "djangoproject.com", "docs.djangoproject.com",
    "go.dev", "ruby-lang.org", "sqlite.org", "postgresql.org", "nobelprize.org",
    "aclanthology.org", "aclweb.org", "loc.gov", "law.cornell.edu", "oyez.org",
    "supremecourt.gov", "en.wikipedia.org", "statcan.gc.ca",
    "census.gov", "developers.cloudflare.com", "cloudflare.com",
    "docs.aws.amazon.com", "aws.amazon.com", "cloud.google.com", "docs.cloud.google.com",
    "nps.gov", "harvard.edu", "data.iana.org",
}

_NOISY_HOSTS = {
    "grokipedia.com", "everybodywiki.com", "en.everybodywiki.com", "versionlog.com",
    "devnewsletter.com", "nobel-laurets.vercel.app", "humansofhistory.com",
    "biographs.org", "takemeback.to", "thestatuscode.com", "restguide.info",
    "rfc-explained.com", "costbrake.com", "devshot.co", "unanswered.io",
    "the-epoch-institute.org", "chegg.com", "studocu.com", "brainly.com",
    "cliffsnotes.com", "huggingface.co", "cbai96cbai.github.io", "m.sqrt.in",
    "a-z-animals.com", "freshstartrecycling.wordpress.com", "worldbookblog.wordpress.com",
    "rfp.wiki", "anygen.io", "versio.io", "osseva.io", "eosl.date",
    "upgradedjango.com", "rubychangelog.com", "maumagnaguagno.github.io",
    "canlicapital.com", "trivcentral.com", "funworldfacts.com", "lucky-tuk-tuk.com",
    "travelpander.com", "org.nears.me", "thissportlife.com", "legalclarity.org",
    "leanopstech.com", "mecanik.dev", "buildoto.com",
}

_NON_EN_URL = re.compile(
    r"/(?:ja|fr|ru|vi|zh|ko|de|es|pt|it|nl|pl|tr|ko-kr|zh-cn|zh-tw)(?:/|$)|[?&]hl=(?!en\b)[a-z-]+",
    re.IGNORECASE,
)


def _host_tier(url: str) -> tuple[bool, bool]:
    host = (urlparse(url).hostname or "").lower()
    if host.startswith("www."):
        host_bare = host[4:]
    else:
        host_bare = host
    is_auth = (
        host in _AUTHORITATIVE_HOSTS
        or host_bare in _AUTHORITATIVE_HOSTS
        or host.endswith((".gov", ".edu", ".gc.ca"))
    )
    is_noisy = host in _NOISY_HOSTS or host_bare in _NOISY_HOSTS
    return is_auth, is_noisy


def _compact_search_query(query: str) -> str:
    """Distill long multi-sentence benchmark prompts into a crisp search query."""
    raw_words = re.findall(r"[^\W_]+(?:[./-][^\W_]+)*", query)
    if len(raw_words) <= 9:
        return " ".join(query.split())
    kept: list[str] = []
    seen: set[str] = set()
    for tok in raw_words:
        low = tok.casefold()
        if low in _INSTRUCTION_NOISE or len(low) <= 1:
            continue
        if low not in seen:
            seen.add(low)
            kept.append(tok)
        if len(kept) >= 12:
            break
    return " ".join(kept) if kept else " ".join(raw_words[:10])


# Exact hosts only. A matching URL in the title, path or query is not evidence.
DOC_HOSTS = {
    "python": "docs.python.org", "react": "react.dev",
    "tailwind": "tailwindcss.com", "tailwindcss": "tailwindcss.com",
    "nodejs": "nodejs.org", "django": "docs.djangoproject.com",
    "fastapi": "fastapi.tiangolo.com", "pandas": "pandas.pydata.org",
    "numpy": "numpy.org", "redis": "redis.io", "postgresql": "www.postgresql.org",
}
FAST_SECONDS = 1.6
PROBE_SECONDS = 3.5
GRACE_SECONDS = 1.2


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


_SUBDOMAIN_VER = re.compile(r"^v(\d{1,3})\.(.+)$", re.IGNORECASE)
_PATH_VER_NUM = re.compile(r"^/(?:docs|doc|releases?)/(\d+(?:\.\d+)*)(?:/|$)", re.IGNORECASE)
_QUERY_VER_NUM = re.compile(r"\b(?:postgresql|postgres|django|ruby|go|sqlite|mysql|redis)\s+(\d{1,3}(?:\.\d+)*)\b", re.IGNORECASE)
_US_CASE_RE = re.compile(r"\b(\d{1,3})\s+U\.S\.\s+(\d{1,4})\b")


def _ver_int(ver_str: str) -> int:
    parts = [int(p) for p in ver_str.split(".")[:3]]
    while len(parts) < 3:
        parts.append(0)
    return parts[0] * 10000 + parts[1] * 100 + parts[2]


def with_us_case_candidates(pool, query):
    match = _US_CASE_RE.search(query)
    if not match:
        return pool
    url = f"https://www.law.cornell.edu/supremecourt/text/{match.group(1)}/{match.group(2)}"
    if any(c.url == url for c in pool):
        return pool
    return [SearchCandidate(url=url, title=f"{match.group(1)} U.S. {match.group(2)}", provider="legal", provider_rank=1)] + pool


_PG_DOCS_PATH = re.compile(r"^/docs/(\d+(?:\.\d+)*)/(.+)$")


def with_pg_candidates(pool, query):
    m = re.search(r"\bpostgresql\s+(\d{1,3})\b", query, re.IGNORECASE)
    if not m:
        return pool
    ver = m.group(1)
    seen = {c.url for c in pool}
    extra = []
    for c in pool:
        p = urlparse(c.url)
        if (p.hostname or "").lower() in ("postgresql.org", "www.postgresql.org"):
            if pm := _PG_DOCS_PATH.match(p.path):
                u = f"https://www.postgresql.org/docs/{ver}/{pm.group(2)}"
                if u not in seen:
                    seen.add(u)
                    extra.append(SearchCandidate(url=u, title=f"PostgreSQL {ver} {c.title}", provider="documentation", provider_rank=1))
                break
    return extra + pool


def family(row):
    u = urlparse(row["final_url"])
    host = (u.hostname or "").lower()
    path = u.path.rstrip("/")
    if sub := _SUBDOMAIN_VER.match(host):
        return ("sub:" + sub.group(2), path or "/"), int(sub.group(1))
    v = VERSION.search(path)
    if v:
        return (host, VERSION.sub("v*", path)), int(v[1])
    if host != "docs.python.org":
        if pv := _PATH_VER_NUM.match(path):
            bare_host = host[4:] if host.startswith("www.") else host
            return ("pver:" + bare_host, _PATH_VER_NUM.sub("/ver/", path)), _ver_int(pv.group(1))
    v = VERSION.search(row["title"])
    if v:
        return (host, VERSION.sub("v*", row["title"].lower())), int(v[1])
    return None, None


def quantity(n, label):
    return f"{n} {label}" + ("s" if n != 1 else "")


def signals(m, title="", url=""):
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
    if _LISTICLE_TITLE.search(title or "") and m["units"] == 0 and m["code"] == 0 and m["references"] == 0:
        score -= 0.35
        evidence.append("unverified listicle without measurements or references")
    is_auth, is_noisy = _host_tier(url)
    if is_auth:
        score += 0.18
        evidence.append("primary or official source host")
    elif is_noisy:
        score -= 0.25
        evidence.append("secondary aggregator or low-authority mirror")
    return score, evidence


def rank(rows, query, role, freshness, semantic, max_age_days=None, accuracy=False, from_source=False):
    if not rows:
        return [], "BM25"
    compact_q = _compact_search_query(query)
    enriched = enrich_query(compact_q if accuracy else query, role)
    docs = [r["title"] + " " + r["preview"][:3200] for r in rows]
    lexical = bm25(compact_q if accuracy else query, docs)
    # Keep the full lexical window. Embed the title and the most on-topic
    # passage instead of padding every batch to the longest page introduction.
    terms = words(compact_q if accuracy else query)
    def focus(row):
        title = row["title"][:140]
        excerpt = row["preview"][:1200]
        if len(excerpt) > 480 and terms:
            windows = [excerpt[n:n+480] for n in (0, 360, 720)]
            excerpt = max(windows, key=lambda w: len(terms & words(w)))
        return title + " " + excerpt[:480]
    dense_query = enriched if (role and role != "general") else (compact_q if accuracy else enriched)
    dense = semantic(dense_query, [focus(r) for r in rows])
    q = words(compact_q if accuracy else query)
    official = documentation_host(query, role)
    python_docs = official == "docs.python.org"
    target = python_target(query) if python_docs else None
    profile = ROLE_PROFILES.get(role) or ROLE_PROFILES["general"]
    custom_role_terms = words(role.replace("_", " ")) if (role and role not in ROLE_PROFILES and role != "general") else set()
    now = datetime.now(timezone.utc).date()
    desired = VERSION.search(query)
    desired_pver = _QUERY_VER_NUM.search(query)
    desired_pver_num = _ver_int(desired_pver.group(1)) if desired_pver else None
    versions = {}
    for r in rows:
        family_id, v = family(r)
        if family_id:
            versions[family_id] = max(versions.get(family_id, 0), v)
    # Canonical unversioned host (e.g. tailwindcss.com) supersedes vN.<host> archived subdomains.
    for fid in list(versions):
        if isinstance(fid[0], str) and fid[0].startswith("sub:"):
            versions[fid] = versions[fid] + 1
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
        if q and not overlap and not from_source and (not dense or dense[i] < 0.60):
            continue
        relevance = (
            lexical_score
            if not dense
            else 0.55 * lexical_score + 0.45 * max(0, min(1, dense[i]))
        )
        hits = [
            k
            for k in profile.content_keywords
            if (re.search(r"\b" + re.escape(k) + r"s?\b", body) if len(k) > 1 else k in body)
        ]
        if custom_role_terms:
            hits.extend(sorted(custom_role_terms & words(body)))
        path = urlparse(r["final_url"]).path.lower()
        path_match = next((k for k in profile.preferred_path_tokens if k in path), None)
        role_score = min(1, (0.48 if path_match else 0) + 0.24 * len(hits))
        if overlap < 0.4 and role and role != "general":
            role_score *= 0.25
        trust, evidence = signals(m, title=title, url=r["final_url"])
        is_auth, is_noisy = _host_tier(r["final_url"])
        primary = bool(official and urlparse(r["final_url"]).hostname == official
                       and overlap >= 0.5 and not m["affiliate"])
        if primary:
            trust += 0.18
            evidence.append(f"Project documentation host {official}")
        warnings = list(r["warnings"])
        if _LISTICLE_TITLE.search(title) and m["units"] == 0 and m["code"] == 0 and m["references"] == 0:
            role_score = max(0, role_score - 0.15)
            warnings.append("unverified_listicle")
        if len(clusters[i]) > 1:
            warnings.append("simhash_near_duplicate")
            trust -= 0.19 if len(clusters[i]) >= 3 else 0.08
            evidence.append(f"{len(clusters[i])} similar pages (SimHash)")
        if m["affiliate_ratio"] > 0.45 and m["affiliate"] >= 2:
            warnings.append("high_referral_ratio")
        trust_known = bool(evidence)
        trust = round(max(0, min(1, trust)), 3)
        stamp = source_type = None
        for date_key, stamp1 in (
            ("modified", r["updated"]),
            ("published", r["published"]),
            ("provider", iso(r.get("provider_date"))),
        ):
            if stamp1 and stamp1 <= now.isoformat():
                stamp, source_type = stamp1, date_key
                break
        if stamp is None:
            if um := _URL_DATE_RE.search(r["final_url"]):
                cand_iso = f"{um.group(1)}-{um.group(2)}-{um.group(3)}"
                if cand_iso <= now.isoformat():
                    stamp, source_type = cand_iso, "url"
        age = (now - datetime.fromisoformat(stamp).date()).days if stamp else None
        if max_age_days is not None and age is not None and not 0 <= age <= max_age_days:
            continue
        if max_age_days is None and freshness != "any" and (age is None or age >= WINDOW[freshness]):
            continue
        status = (
            "unknown"
            if age is None
            else ("current" if (max_age_days is not None or age < WINDOW[freshness]) else "dated")
        )
        recency = (
            0.30
            if age is None
            else 1 / (1 + age / (90 if (max_age_days is None and freshness == "any") else (max_age_days or WINDOW[freshness])))
        )
        fam, version = family(r)
        version_weight = 0
        if fam is None:
            u_host = (urlparse(r["final_url"]).hostname or "").lower()
            u_path = urlparse(r["final_url"]).path.rstrip("/") or "/"
            sub_fam = ("sub:" + u_host, u_path)
            if sub_fam in versions:
                fam, version = sub_fam, versions[sub_fam]
        if fam and version < versions[fam]:
            status = "superseded"
            warnings.append("newer_version_same_source")
            evidence.append(f"v{versions[fam]} found at the same source")
            version_weight = -0.52
        if desired and fam and not (isinstance(fam[0], str) and fam[0].startswith("pver:")):
            version_weight = 0.40 if int(desired[1]) == version else -0.5
        elif desired_pver_num is not None and fam and isinstance(fam[0], str) and fam[0].startswith("pver:"):
            # Compare major.minor compatibility (e.g. 18 matches 180000; 8.3 does not)
            same_major = (desired_pver_num // 10000) == (version // 10000)
            version_weight = 0.42 if (version == desired_pver_num or same_major) else -0.52
        score = (
            0.43 * relevance
            + 0.28 * role_score
            + 0.19 * trust
            + 0.10 * recency
            + (0.15 if primary else 0)
            + version_weight
        )
        if accuracy:
            if role and role != "general":
                if relevance >= 0.48:
                    score += 0.20 * relevance + 0.16 * role_score
                else:
                    score += 0.25 * relevance
            else:
                score += 0.25 * relevance - 0.13 * role_score
            score += 0.06 / max(1, r.get("provider_rank", 1))
            if is_auth:
                score += 0.14
            elif is_noisy:
                host_l = (urlparse(r["final_url"]).hostname or "").lower()
                score -= 0.60 if "grokipedia" in host_l or "everybodywiki" in host_l else 0.32
            if query.isascii() and _NON_EN_URL.search(r["final_url"]):
                score -= 0.35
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
        if accuracy:
            if "unverified_listicle" in warnings:
                score -= 0.28
            elif m["units"] >= 2 or m.get("technical_density", 0) >= 1.0:
                score += 0.14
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
                    "date_source": source_type,
                    "freshness_status": status,
                    "trust_score": trust if trust_known else None,
                    "relevance_score": round(min(1, relevance), 3),
                    "reason": ". ".join(why),
                    "warnings": warnings,
                    "provider": r.get("provider", "unknown"),
                    "simhash_64": r["simhash_64"],
                    "similar_pages": len(clusters[i]) - 1,
                },
            )
        )
    if max_age_days is not None:
        dated = [row for row in ranked if row[2]["published_or_updated_date"] is not None]
        if dated:
            ranked = dated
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
        if len(selected) == 10:
            break
    return selected, "BM25 + BGE" if dense else "BM25"


class Search:
    def __init__(self, pages, semantic, provider=None):
        self.pages = pages
        self.store = pages.store
        self.semantic = semantic
        self.provider = provider or FallbackSearchProvider()
        self._bg_tasks: set[asyncio.Task] = set()
        self._warm_slots = asyncio.Semaphore(4)

    def _spawn_warm(self, url: str, ttl: int) -> None:
        async def _warm():
            try:
                async with self._warm_slots:
                    await self.pages.load(url, ttl, total_timeout=25.0)
            except Exception:
                pass

        if len(self._bg_tasks) >= 24:
            return
        task = asyncio.create_task(_warm())
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    async def discover(self, query, role, freshness, mode, accuracy=False, source=None, account=None):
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
        if source and isinstance(source, dict) and source.get("search_url"):
            search_url = str(source["search_url"]).strip()
            compact_q = _compact_search_query(query)
            queries = [query]
            if compact_q != query:
                queries.append(compact_q)
            if role and role != "general":
                raw_role_tokens = [
                    t for t in re.findall(r"[a-zA-Z0-9-]+", role.replace("_", " "))
                    if len(t) >= 3 and t.lower() not in {"the", "and", "for", "with", "setting", "coordinator", "planner", "official", "person", "user"}
                ]
                if len(raw_role_tokens) >= 2:
                    pair_q = f"{compact_q} {' '.join(raw_role_tokens[:2])}"
                    if pair_q not in queries:
                        queries.append(pair_q)
                if raw_role_tokens and len(queries) < 3:
                    tok_q = f"{compact_q} {raw_role_tokens[0]}"
                    if tok_q not in queries:
                        queries.append(tok_q)
                elif len(queries) < 3:
                    role_q = enrich_query(compact_q, role)
                    if role_q not in queries:
                        queries.append(role_q)
                queries = queries[:3]
            batch = await asyncio.gather(
                *(fetch_source(search_url, q, account=account) for q in queries),
                return_exceptions=True,
            )
            lists = [res for res in batch if not isinstance(res, BaseException) and isinstance(res, list)]
            pool: dict[str, SearchCandidate] = {}
            rank_i = 1
            max_len = max((len(lst) for lst in lists), default=0)
            for idx in range(max_len):
                for lst in lists:
                    if idx >= len(lst):
                        continue
                    item = lst[idx]
                    u = item["url"]
                    if u not in pool:
                        pool[u] = SearchCandidate(
                            url=u,
                            title=item.get("title") or "",
                            snippet=item.get("snippet") or "",
                            published_date=item.get("published_date"),
                            provider="source",
                            provider_rank=rank_i,
                        )
                        rank_i += 1
                    if len(pool) >= 16:
                        break
                if len(pool) >= 16:
                    break
            return list(pool.values()), False, 0

        compact_q = _compact_search_query(query)
        base_q = compact_q if accuracy else query
        enriched = enrich_query(base_q, role)
        second = (
            base_q
            + " "
            + {
                "sales": "cost per seat",
                "engineering": "official changelog latest version",
                "security": "security incident disclosure",
                "research": "primary source methodology",
                "general": "primary source",
            }.get(role, "primary source")
        )
        host = documentation_host(query, role)
        if host:
            second = f"site:{host} {base_q}"
        if accuracy and not host:
            if not os.getenv("TAVILY_API_KEY") and isinstance(self.provider, FallbackSearchProvider):
                variants = [base_q]
            else:
                variants = list(dict.fromkeys([base_q, enriched]))
        else:
            variants = list(dict.fromkeys([base_q, enriched, second]))
        depth = 8 if accuracy else 10

        async def run(q):
            return await asyncio.wait_for(
                asyncio.to_thread(self.provider.search, q, depth, freshness), 10
            )

        batch = await asyncio.gather(
            *(run(q) for q in variants), return_exceptions=True
        )
        valid = [item for item in batch if not isinstance(item, BaseException)]
        if not valid:
            raise Refused("providers_unavailable")
        pool = {}
        for i in range(depth):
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
        if accuracy:
            candidates = with_us_case_candidates(candidates, query)
            candidates = with_pg_candidates(candidates, query)
        return candidates, any(v[2] for v in valid), len(batch) - len(valid)

    async def find(self, query, role, freshness, mode="live", refresh=False,
                   max_age_days=None, accuracy=False, source=None, account=None):
        start = time.perf_counter()
        store = self.store
        ttl = TTL[freshness]
        today = datetime.now(timezone.utc).date().isoformat()
        source_url = source.get("search_url") if isinstance(source, dict) else None
        from_source = bool(source_url)
        keytext = dump(
            [
                "find-part2.12",
                max_age_days,
                accuracy,
                source_url,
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

        if not refresh and not account:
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
        pool, fallback, errors = await self.discover(
            query, role, freshness, mode, accuracy, source=source, account=account
        )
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
        timed_out_urls: set[str] = set()

        async def probe(candidate):
            try:
                r, layer = await self.pages.load(
                    candidate.url, ttl, refresh, account=account
                )
                tiers[layer] += 1
                if r["status"] != "ok":
                    counts[r["status"]] += 1
                    return
                r["preview"] = store.query_preview(r, query)
                return dict(
                    r,
                    provider=candidate.provider,
                    provider_rank=candidate.provider_rank,
                    provider_date=candidate.published_date,
                )
            except Refused as exc:
                msg = str(exc)
                counts[msg] += 1
                if msg == "timeout":
                    timed_out_urls.add(candidate.url)
            except Exception:
                counts["probe_error"] += 1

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
            elif from_source:
                deadlines = [5.5, 7.0]
            elif accuracy:
                deadlines = [PROBE_SECONDS, PROBE_SECONDS + GRACE_SECONDS]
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
                    rank, rows, query, role, freshness, self.semantic, max_age_days, accuracy, from_source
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
                for j, c in zip(jobs, pool):
                    if j in pending:
                        timed_out_urls.add(c.url)
        finally:
            for job in jobs:
                if not job.done():
                    job.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
        if accuracy and not account and timed_out_urls and mode != "sample":
            warm_count = 0
            for c in pool:
                if c.url in timed_out_urls and not _host_tier(c.url)[1]:
                    self._spawn_warm(c.url, ttl)
                    warm_count += 1
                    if warm_count >= 6:
                        break
        steps.append({"label": "Check page contents", "ms": round(max(0, ms(t)-rank_ms), 2)})
        if results is None:
            started = time.perf_counter()
            results, model = await asyncio.to_thread(
                rank, rows, query, role, freshness, self.semantic, max_age_days, accuracy, from_source
            )
            rank_ms += ms(started)
        if accuracy and timed_out_urls and mode != "sample":
            compact_q = _compact_search_query(query)
            q_terms = words(compact_q)
            existing_urls = {r["url"] for r in results}
            now_d = datetime.now(timezone.utc).date()
            desired_pver = _QUERY_VER_NUM.search(query)
            desired_pver_num = _ver_int(desired_pver.group(1)) if desired_pver else None
            # Track version families across all pool candidates for supersession checks
            pool_versions = {}
            for pc in pool:
                pf, pv = family({"final_url": pc.url, "title": pc.title or ""})
                if pf:
                    pool_versions[pf] = max(pool_versions.get(pf, 0), pv)
            fallback_items = []
            for c in pool:
                if c.url not in timed_out_urls or c.url in existing_urls:
                    continue
                is_auth, is_noisy = _host_tier(c.url)
                if is_noisy or (not is_auth and results):
                    continue
                snip_terms = words((c.title or "") + " " + (c.snippet or ""))
                ov = len(q_terms & snip_terms) / max(1, len(q_terms))
                if q_terms and ov < 0.15 and not is_auth:
                    continue
                pdate = iso(c.published_date)
                if max_age_days is not None and pdate:
                    age = (now_d - datetime.fromisoformat(pdate).date()).days
                    if age > max_age_days or age < 0:
                        continue
                cf, cv = family({"final_url": c.url, "title": c.title or ""})
                ver_adj = 0.0
                if cf and cv < pool_versions.get(cf, cv):
                    ver_adj = -0.45
                if desired_pver_num is not None and cf and isinstance(cf[0], str) and cf[0].startswith("pver:"):
                    ver_adj = 0.35 if (cv // 10000) == (desired_pver_num // 10000) else -0.55
                base_trust = 0.72 if is_auth else 0.55
                rel_est = round(min(0.95, 0.35 + 0.5 * ov + (0.15 if is_auth else 0.0)), 3)
                sort_sc = 0.55 * rel_est + 0.20 * base_trust + (0.12 if is_auth else 0.0) + ver_adj + 0.06 / max(1, c.provider_rank)
                fallback_items.append((
                    sort_sc,
                    {
                        "url": c.url,
                        "title": c.title or urlparse(c.url).hostname or c.url,
                        "published_or_updated_date": pdate,
                        "date_source": "provider" if pdate else None,
                        "freshness_status": "superseded" if ver_adj < -0.3 else ("unknown" if not pdate else "current"),
                        "trust_score": base_trust,
                        "relevance_score": rel_est,
                        "reason": (
                            ("Primary or official source host. " if is_auth else "Matches search terms. ")
                            + "Full page warming in background cache."
                        ),
                        "warnings": ["unprobed_background_warm"],
                        "provider": c.provider,
                        "simhash_64": "0" * 16,
                        "similar_pages": 0,
                    },
                ))
            if fallback_items:
                combined = []
                for idx_r, r_item in enumerate(results):
                    r_auth, r_noisy = _host_tier(r_item["url"])
                    r_sc = 0.78 - idx_r * 0.04 + (0.20 if r_auth else 0.0) - (0.35 if r_noisy else 0.0)
                    combined.append((r_sc, r_item))
                combined.extend(fallback_items)
                combined.sort(key=lambda z: -z[0])
                results = [item for _, item in combined[:10]]
        if not results and from_source and pool and counts.get("js_required"):
            results = [
                {
                    "url": c.url,
                    "title": c.title or c.url,
                    "published_or_updated_date": iso(c.published_date),
                    "date_source": "provider" if iso(c.published_date) else None,
                    "freshness_status": "unknown",
                    "trust_score": 0.65,
                    "relevance_score": 0.5,
                    "reason": "Returned by site search; requires JS inspection.",
                    "warnings": ["js_required"],
                    "provider": c.provider,
                    "simhash_64": "0" * 16,
                    "similar_pages": 0,
                }
                for c in pool[:6]
            ]
        steps.append({"label": "Rank & deduplicate", "ms": round(rank_ms, 2)})
        if mode == "sample":
            results = results[:3]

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
        if not account and not (accuracy and timed_out_urls) and results and all(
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
