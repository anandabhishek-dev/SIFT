"""One fetch and one parse for discovery, inspection, and evidence."""

import asyncio
import html
import time
from dataclasses import replace

from backend.inspector.browser import render
from backend.inspector.fetch import Refused, canonical, download
from backend.inspector.parse import clean, flagged, parse
from backend.inspector.structure import pdf_html

from .cache import digest, dump
from .native import fingerprint, scan
from .sample import samples
from .tokens import count


def analyze(doc, mode="http"):
    if doc.mime == "application/pdf" and doc.status == 200:
        source = pdf_html(doc.binary)
        mode = "pdf"
    elif doc.mime in ("text/plain", "text/markdown") and doc.status == 200:
        paragraphs = "".join(
            f"<p>{html.escape(block.strip())}</p>"
            for block in doc.text.split("\n\n")
            if block.strip()
        )
        source = f"<html><body><main>{paragraphs or '<p>' + html.escape(doc.text) + '</p>'}</main></body></html>"
        mode = "text"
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
        self._auth_pages: dict[tuple[str, str], tuple[dict, object]] = {}

    def _auth_key(self, account: dict | None) -> str:
        return digest(dump(account))[:16] if account else ""

    def parsed(self, row, account: dict | None = None):
        if account:
            entry = self._auth_pages.get((row["url"], self._auth_key(account)))
            if entry:
                return entry[1]
        return self.store.parsed(row)

    def one(self, url: str, slice_id: str, account: dict | None = None):
        if account:
            entry = self._auth_pages.get((url, self._auth_key(account)))
            if entry:
                for s in entry[1].slices:
                    if s.slice_id == slice_id:
                        return s
                return None
        return self.store.one(url, slice_id)

    async def load(self, url, ttl=1800, refresh=False, allow_js=False, account=None, total_timeout=None):
        url = canonical(url)
        load_kw = {"total_timeout": total_timeout} if total_timeout is not None else {}
        if account:
            akey = self._auth_key(account)
            if not refresh and (url, akey) in self._auth_pages:
                cached_row, cached_page = self._auth_pages[(url, akey)]
                if cached_page.status != "js_required" or not allow_js:
                    return cached_row, "L3"
            async with self.fetch_slots:
                try:
                    doc = await self.loader(url, None, account=account, **load_kw)
                except TypeError:
                    try:
                        doc = await self.loader(url, None, account=account)
                    except TypeError:
                        doc = await self.loader(url, None)
            result = await asyncio.to_thread(analyze, doc, "http")
            if result[0].status == "js_required" and allow_js:
                try:
                    async with self.browser_slots:
                        doc = await asyncio.to_thread(self.renderer, doc)
                    result = await asyncio.to_thread(analyze, doc, "browser")
                except Refused as exc:
                    p = result[0]
                    result = (
                        replace(p, warnings=tuple(sorted(set(p.warnings) | {str(exc)}))),
                        *result[1:],
                    )
            page, stats, sha, sim, full_tokens, preview = result
            row = {
                "url": url,
                "final_url": doc.url,
                "title": stats.get("title"),
                "published": stats.get("published"),
                "updated": stats.get("updated"),
                "status": page.status,
                "simhash_64": sim,
                "content_sha256": sha,
                "etag": doc.etag,
                "metrics": stats,
                "warnings": list(page.warnings),
                "mode": page.mode,
                "full_tokens": full_tokens,
                "checked": time.time(),
                "changed": 0,
                "preview": preview,
            }
            if len(self._auth_pages) >= 64:
                self._auth_pages.pop(next(iter(self._auth_pages)))
            self._auth_pages[(url, akey)] = (row, page)
            return row, "L3"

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
                    if sample:
                        doc = sample
                    else:
                        etag = (
                            old["etag"]
                            if old and old["mode"] != "browser" and old["final_url"] == url
                            else None
                        )
                        try:
                            doc = await self.loader(url, etag, **load_kw)
                        except TypeError:
                            doc = await self.loader(url, etag)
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
