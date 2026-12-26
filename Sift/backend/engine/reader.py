"""Compact outline and single-slice reads. Evidence is extractive only."""

import asyncio
import re
import time

from backend.inspector.fetch import Refused, canonical
from backend.inspector.parse import outline
from backend.search.service import ms

from .cache import digest, dump
from .tokens import count, method


def trace(tier, t, label):
    elapsed = ms(t)
    return {
        "tier": tier,
        "elapsed_ms": elapsed,
        "steps": [{"label": label, "ms": elapsed}],
    }


def sentences(text):
    # Break only on sentence terminators followed by whitespace. Never infer missing language.
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


class Reader:
    def __init__(self, pages, semantic):
        self.pages = pages
        self.store = pages.store
        self.semantic = semantic

    async def inspect(self, url, query, refresh=False, account=None, limit=40):
        t = time.perf_counter()
        url = canonical(url)
        keybase = dump(
            ["outline", limit, url, query, bool(getattr(self.semantic, "model", None))]
        )

        def key():
            return digest(self.store.epoch() + keybase)

        if not refresh and not account:
            hit, tier = await self.store.get(key())
            if hit:
                return {**hit, "trace": trace(tier, t, "Read cached outline")}
        row, tier = await self.pages.load(url, refresh=refresh, allow_js=True, account=account, total_timeout=18.0)
        page = self.pages.parsed(row, account=account)
        res = await asyncio.to_thread(outline, page, query, limit=limit, semantic=self.semantic)
        res.update(
            full_tokens=row["full_tokens"],
            token_method=method(),
            content_sha256=row["content_sha256"],
            changed=bool(row["changed"]),
            source_url=row["final_url"],
        )
        if (
            not account
            and row["status"] == "ok"
            and (self.store.page(url) or {}).get("content_sha256")
            == row["content_sha256"]
        ):
            await self.store.put(key(), res, row["checked"] + 1800)
        return {**res, "trace": trace(tier, t, "Inspect page")}

    async def open(self, url, slice_id, claim=None, account=None):
        t = time.perf_counter()
        row, tier = await self.pages.load(url, allow_js=True, account=account, total_timeout=18.0)
        if row["status"] != "ok":
            raise Refused(row["status"])
        s = self.pages.one(row["url"], slice_id, account=account)
        if not s:
            raise Refused("slice_missing_or_changed")
        if claim is not None:
            # Conservative matching disallows removing qualifiers like "up to".
            supported = s.kind == "section" and claim in sentences(s.text)
            quotes = [claim] if supported else []
        else:
            supported = None
            quotes = sentences(s.text)[:1] if s.kind == "section" else []
        used = count(s.text)
        return {
            "url": row["url"],
            "source_url": row["final_url"],
            "slice_id": s.slice_id,
            "kind": s.kind,
            "heading": s.heading,
            "text": s.text,
            "data": s.data,
            "quotes": quotes,
            "claim_supported": supported,
            "date": row.get("updated") or row.get("published"),
            "warnings": list(row.get("warnings") or ()),
            "content_sha256": row["content_sha256"],
            "full_tokens": row["full_tokens"],
            "slice_tokens": used,
            "token_method": method(),
            "slice_savings_percent": round(
                100 * (1 - used / max(1, row["full_tokens"])), 2
            ),
            "trace": trace(tier, t, "Read selected slice"),
        }
