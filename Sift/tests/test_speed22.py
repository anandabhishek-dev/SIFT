import asyncio
from test_contract import Fixture, client, call
from backend.search import service
from backend.inspector.parse import parse, outline
from backend.inspector.fetch import Document
from backend.search.providers import TavilyProvider


def test_tavily_reuses_client(monkeypatch):
    import tavily
    clients = []
    class Fake:
        def __init__(self, api_key):
            clients.append(self)
        def search(self, **kwargs):
            return {"results": []}
    monkeypatch.setattr(tavily, "TavilyClient", Fake)
    provider = TavilyProvider("dummy")
    provider.search("one")
    provider.search("two")
    assert len(clients) == 1


def test_definite_section_skips_inference():
    page = parse(Document("https://manual.example/", "<h2>Webhook retries</h2><p>Webhook retries happen twice.</p><h2>Billing</h2><p>Contact support.</p>"))
    def forbidden(*args):
        raise AssertionError("Unneeded inference")
    assert outline(page,"Webhook retries",semantic=forbidden)["recommended_slice_id"] == page.slices[0].slice_id


def test_ambiguous_still_uses_bge():
    page = parse(Document("https://manual.example/", "<h2>Apple</h2><p>Fruit.</p><h2>Motor</h2><p>Vehicle.</p>"))
    assert outline(page,"car",semantic=lambda q,d: [0,1])["recommended_slice_id"] == page.slices[1].slice_id


def test_priority_and_slow_tail(monkeypatch):
    monkeypatch.setattr(service,"FAST_SECONDS",.12)
    class F(Fixture):
        async def load(self,url,etag):
            if url.endswith("/slow"):
                await asyncio.sleep(.55)
            return await super().load(url,etag)
    docs={"https://manual.example/"+k:f"<title>Upload methods {k}</title><p>Upload methods for {k}.</p>" for k in ["one","two","three","four","five","slow"]}
    with client(F(docs)) as c:
        result=call(c,"find",query="upload methods")
        assert result["filtered"]["probe_budget"] == 1
        assert len(result["results"])==3
        assert "probe_budget" not in call(c,"find",query="upload methods",refresh=True)["filtered"]
