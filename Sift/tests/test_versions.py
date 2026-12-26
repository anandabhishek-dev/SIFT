from test_contract import Fixture, client, call
from backend.search.service import with_python_candidates
from backend.inspector.fetch import Document

def url(v):
    return f"https://docs.python.org/{v}/tutorial/datastructures.html"

class Archive(Fixture):
    async def load(self, link, etag):
        if link == url("3"):
            return Document(link,"<title>Python list methods</title><p>Python list methods include append.</p>")
        return await super().load(link,etag)

def test_archived_results():
    f = Archive({url(v):f"<title>Python {v} list methods</title><p>Python list methods include append.</p>" for v in ("3.7","release/2.6")})
    with client(f) as c:
        for query, expected in [("Python list methods","3"),("Python 3.7 list methods","3.7")]:
            r = call(c,"find",query=query,role="engineering")
            assert [item["url"] for item in r["results"]] == [url(expected)]
    assert len(f.searches)==6

def test_unavailable_default():
    class Blocked(Archive):
        async def load(self,link,etag):
            if link==url("3"):
                return Document(link,"<title>Login</title><p>Sign in to continue</p><input type=password>")
            return await super().load(link,etag)
    with client(Blocked({url("3.7"):"<title>Python list methods</title><p>Python list methods include append.</p>"})) as c:
        r=call(c,"find",query="Python list methods",role="engineering")
        assert r["results"][0]["url"]==url("3.7")
        assert "version_specific_documentation" in r["results"][0]["warnings"]
