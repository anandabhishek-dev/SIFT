import asyncio
import os
import socket

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.api import create_app
from backend.engine.cache import Store
from backend.engine.native import bm25, distance, fingerprint, scan
from backend.engine.pages import Pages
from backend.inspector.browser import render
from backend.inspector.fetch import (
    Document,
    Refused,
    canonical,
    download,
    public_address,
)
from backend.search.providers import FallbackSearchProvider, TavilyProvider
from backend.search.semantic import Semantic


def test_native_offsets_and_metadata():
    body, m = scan("""<title>Example &amp; Co</title><link rel="canonical" href="/ref">
       <script type="application/ld+json">{"@graph":[{"datePublished":"2024-05-10"}]}</script>
       <meta property="article:modified_time" content="2026-02-28T02:00:00Z"><p>ok</p>""")
    assert (
        m["canonical"] == "/ref"
        and m["published"] == "2024-05-10"
        and m["updated"] == "2026-02-28"
    )
    assert m["title"] == "Example & Co" and "<script" not in body
    assert (
        bm25(
            "v4 error-345 Python 3.14", ["Python 3.14 v4 error-345", "Python 3.13 v3"]
        )[0]
        > 1
    )
    assert bm25("abc", ["", ""]) == [0, 0]
    assert (
        distance(fingerprint("same three words"), fingerprint("SAME THREE WORDS")) == 0
    )


def test_reject_encoding_or_too_many():
    with pytest.raises(Refused):
        canonical("http://name:pass@example.org")
    with pytest.raises(Refused):
        canonical("file:///etc")
    with pytest.raises(Refused):
        canonical("https://example.org:8443/path")


@pytest.mark.parametrize(
    "addr",
    ["::1", "127.0.0.1", "192.168.1.1", "169.254.1.1", "10.0.0.1", "::ffff:7f00:1"],
)
def test_address_guard(monkeypatch, addr):
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *a, **kw: [(0, 0, 0, 0, (addr, 80))]
    )
    with pytest.raises(Refused):
        public_address("test", 80)


def test_http_redirect_and_conditional(monkeypatch):
    def resolve(name, *args, **kwargs):
        return [
            (0, 0, 0, 0, ("127.0.0.1" if name == "private.example" else "1.1.1.1", 443))
        ]

    monkeypatch.setattr(socket, "getaddrinfo", resolve)

    def handle(req):
        assert req.url.host == "1.1.1.1" and req.headers["host"] == "test.example"
        assert req.extensions["sni_hostname"] == "test.example"
        if req.url.path == "/doc":
            assert req.headers["if-none-match"] == '"x"'
            return httpx.Response(304)
        if req.url.path == "/pdf":
            return httpx.Response(
                200, headers={"Content-Type": "application/pdf"}, content=b"PDF"
            )
        if req.url.path == "/api":
            return httpx.Response(
                200,
                headers={"Content-Type": "text/html", "etag": "ok"},
                content=b"<p>Real content</p>",
            )
        return httpx.Response(
            302, headers={"location": "https://private.example/redirect"}
        )

    async def check():
        t = httpx.MockTransport(handle)
        assert (await download("https://test.example/doc", '"x"', t)).status == 304
        assert (await download("https://test.example/pdf", None, t)).binary == b"PDF"
        assert (await download("https://test.example/api", None, t)).etag == "ok"
        with pytest.raises(Refused, match="non_public_host"):
            await download("https://test.example/", None, t)

    asyncio.run(check())


def test_fallback_and_primary(monkeypatch):
    import ddgs
    import tavily

    class Fake:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def search(self, **kw):
            assert kw["time_range"] == "week"
            return {"results": [{"url": "https://primary.example", "title": "API"}]}

        def text(self, q, **kw):
            assert kw["backend"] == "duckduckgo" and kw["timelimit"] == "w"
            return [
                {
                    "href": "https://fallback.example",
                    "title": "fallback",
                    "body": "Example",
                }
            ]

    monkeypatch.setattr(tavily, "TavilyClient", Fake)
    monkeypatch.setattr(ddgs, "DDGS", Fake)
    for key, expected in [("", "ddgs"), ("fake", "tavily")]:
        matches, provider, fallback = FallbackSearchProvider(
            TavilyProvider(key)
        ).search("API", 3, "week")
        assert (
            provider == expected
            and matches[0].provider == expected
            and fallback == (not key)
        )


def test_only_inspect_or_open_may_render():
    url = "https://test.example/"
    renders = []
    loaded = []

    async def load(url, tag):
        loaded.append(url)
        return Document(url, "<div id='root'></div><script>abc()</script>")

    def render_doc(d):
        renders.append(d)
        return Document(url, "<h1>Welcome</h1><p>Rendered through the browser</p>")

    async def check():
        p = Pages(Store(":memory:"), load, render_doc)
        first = await p.load(url)
        assert first[0]["status"] == "js_required" and not renders
        second = await p.load(url, allow_js=True)
        assert second[0]["mode"] == "browser" and second[0]["status"] == "ok"
        assert len(loaded) == len(renders) == 1

    asyncio.run(check())


def test_single_flight():
    loaded = []

    async def load(url, etag):
        loaded.append(url)
        await asyncio.sleep(0.005)
        return Document(url, "<p>Hello.</p>")

    async def check():
        p = Pages(Store(":memory:"), load)
        rows = await asyncio.gather(*(p.load("https://test.example") for _ in range(5)))
        assert len(loaded) == 1 and sum(t == "L2" for r, t in rows) == 4

    asyncio.run(check())


def test_redis_down():
    class Down:
        async def get(self, k):
            raise ConnectionError

    with TestClient(
        create_app(store=Store(":memory:", Down()), semantic=Semantic(False))
    ) as c:
        for expected in ("Sample", "L2"):
            res = c.post("/find", json={"query": "Northwind Cloud", "mode": "sample"})
            assert res.json()["trace"]["tier"] == expected
        for bad in (
            {"query": " "},
            {"query": "abc", "role": "admin"},
            {"query": "ok", "refresh": "yes"},
            {"query": "ok", "unexpected": 3},
        ):
            assert c.post("/find", json=bad).status_code == 422


@pytest.mark.skipif(
    not os.getenv("SIFT_TEST_REAL"),
    reason="Install optional runtime and prefetch weights first",
)
def test_onnx_semantics():
    semantic = Semantic()
    scores = semantic(
        "uploads allowed per minute",
        ["technical error messages", "rate limit 100 req/min"],
    )
    assert scores and scores[1] > scores[0]


@pytest.mark.skipif(
    not os.getenv("SIFT_TEST_REAL"), reason="Install Playwright Chromium first"
)
def test_actual_browser(monkeypatch):
    monkeypatch.setenv("INSPECT_JS_HOSTS", "js.example")
    doc = Document(
        "https://js.example/",
        """<html><body><div id="root"></div><script>
        document.getElementById('root').textContent='A rendered answer exists here after JavaScript runs.'
        </script></body></html>""",
    )
    assert '<div id="root">A rendered answer' in render(doc).text
