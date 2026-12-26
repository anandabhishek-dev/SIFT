import asyncio
from test_contract import Fixture, call, client
from backend.search import service


def test_official_target_and_spoof():
    official = "https://docs.python.org/3/tutorial/"
    other = "https://docs.python.org.example.com/3/tutorial/"
    html = "<title>Python list methods</title><p>Python list methods include append and pop.</p>"
    f = Fixture({other: html, official: html})
    with client(f) as c:
        r = call(c, "find", query="Python list methods", role="engineering")
        assert r["results"][0]["url"] == official
        assert "Project documentation host" in r["results"][0]["reason"]
        assert any("site:docs.python.org" in q for q in f.searches)
        assert len(f.searches) == 3
    assert service.documentation_host("Python list methods", "sales") is None


def test_slow_tail_and_cache(monkeypatch):
    monkeypatch.setattr(service, "PROBE_SECONDS", .15)
    class Slow(Fixture):
        cancelled = False
        async def load(self, url, etag):
            if url.endswith("/slow"):
                try:
                    await asyncio.sleep(5)
                finally:
                    self.cancelled = True
            return await super().load(url, etag)
    f = Slow({"https://manual.example/"+k: f"<title>Upload guide {k}</title><p>Upload via API for {k}</p>"
              for k in ["images","pdf","video","slow"]})
    with client(f) as c:
        r = call(c,"find",query="upload")
        assert len(r["results"]) == 3 and f.cancelled
        assert r["filtered"]["probe_budget"] == 1
        assert call(c,"find",query="upload")["trace"]["tier"] == "L2"


def test_pending_official_gets_grace(monkeypatch):
    monkeypatch.setattr(service, "PROBE_SECONDS", .05)
    class Delayed(Fixture):
        async def load(self, url, etag):
            if url.startswith("https://docs.python.org/"):
                await asyncio.sleep(.18)
            return await super().load(url, etag)
    official = "https://docs.python.org/3/tutorial/"
    f = Delayed({u: "<title>Python list methods</title><p>Python list methods and examples.</p>"
                 for u in ["https://manual.example/a","https://manual.example/b","https://manual.example/c",official]})
    with client(f) as c:
        r = call(c,"find",query="Python list methods",role="engineering")
        assert r["results"][0]["url"] == official
        assert not r["filtered"].get("probe_budget")
