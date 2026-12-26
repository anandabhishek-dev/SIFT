"""One fetch and one parse for discovery, inspection, and evidence."""

import asyncio
import time
from dataclasses import replace

from backend.inspector.browser import render
from backend.inspector.fetch import Refused, canonical, download
from backend.inspector.parse import clean, flagged, parse
from backend.inspector.structure import pdf_html

from .cache import digest
from .native import fingerprint, scan
from .sample import samples
from .tokens import count


def analyze(doc, mode="http"):
    if doc.mime == "application/pdf" and doc.status == 200:
        source = pdf_html(doc.binary)
        mode = "pdf"
    else:
        source = doc.text
    body, m = scan(source)
    if m["overflow"]:
        raise Refused("excessive_nesting")
    page = parse(replace(doc, text=body), mode, bool(m["scripts"]))
    warnings = set(page.warnings)
    if m["comments"] or m["hidden"]:
        warnings.add("hidden_content_removed")
    if m["instruction"] or flagged(m["title"]):
        warnings.add("prompt_injection_suspected")
    if mode == "pdf":
        warnings.add("pdf_layout_inferred")
    if m["login"] and page.status == "ok" and len(body) < 1600:
        page = replace(page, status="login_required", slices=())
        warnings.add("login_required")
    page = replace(page, warnings=tuple(sorted(warnings)))
    title = clean(m["title"])
    m["title"] = (
        title[:170]
        if title and not flagged(title)
        else (page.slices[0].heading if page.slices else "")
    )
    text = "\n".join((x.heading + "\n" + x.text) for x in page.slices)
    visible = "\n".join(x.text for x in page.slices)
    m["word_count"] = len(visible.split())
    m["affiliate_ratio"] = round(m["affiliate"] / max(1, m["links"]), 3)
    m["repetition_ratio"] = round(m["repeats"] / max(1, m["headings"]), 3)
    m["technical_density"] = round(
        (m["units"] + m["code"] + m["references"]) / max(1, m["word_count"]) * 100, 3
    )
    return (
        page,
        m,
        digest(doc.binary or doc.text),
        fingerprint(visible),
        count(visible),
        text[:6000],
    )


class Pages:
    def __init__(self, store, loader=download, renderer=render):
        self.store, self.loader, self.renderer = store, loader, renderer
        self.locks = [asyncio.Lock() for _ in range(101)]
        self.fetch_slots = asyncio.Semaphore(8)
        self.browser_slots = asyncio.Semaphore(1)

    async def load(self, url, ttl=1800, refresh=False, allow_js=False):
        url = canonical(url)
        async with self.locks[hash(url) % len(self.locks)]:
            old = self.store.page(url)
            sample = samples.get(url)
            cached = old and time.time() - old["checked"] < (
                ttl if old["status"] == "ok" else min(60, ttl)
            )
            tier = "L2"
            if cached and not refresh:
                if old["status"] != "js_required" or not allow_js:
                    return old, tier
                doc = self.store.original(url)
            else:
                async with self.fetch_slots:
                    tier = "Sample" if sample else "L3"
                    doc = sample or await self.loader(
                        url,
                        old["etag"]
                        if old and old["mode"] != "browser" and old["final_url"] == url
                        else None,
                    )
                    if doc.status == 304:
                        if not old:
                            raise Refused("missing_snapshot")
                        self.store.renew(url)
                        if old["status"] != "js_required" or not allow_js:
                            return self.store.page(url), tier
                        doc = self.store.original(url)
                    elif (
                        old
                        and old["content_sha256"] == digest(doc.binary or doc.text)
                        and old["status"] == "ok"
                        and old["etag"] == doc.etag
                        and doc.status == 200
                        and old["final_url"] == doc.url
                    ):
                        self.store.renew(url)
                        return self.store.page(url), tier
            try:
                result = await asyncio.to_thread(
                    analyze, doc, "sample" if sample else "http"
                )
                if result[0].status == "js_required" and allow_js:
                    try:
                        async with self.browser_slots:
                            doc = await asyncio.to_thread(self.renderer, doc)
                        result = await asyncio.to_thread(analyze, doc, "browser")
                        tier = "L3"
                    except Refused as exc:
                        p = result[0]
                        result = (
                            replace(
                                p, warnings=tuple(sorted(set(p.warnings) | {str(exc)}))
                            ),
                            *result[1:],
                        )
                self.store.save(url, doc, *result, old)
                return self.store.page(url), tier
            except (ValueError, RecursionError, TypeError) as exc:
                raise Refused("parse_error") from exc
