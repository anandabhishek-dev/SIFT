"""No live search, external requests or credentials needed."""
import base64
import unittest

import httpx

from backend.hosting_guard import HostedGuard

URL = "https://docs.northwind.invalid/api/rate-limits"


async def echo(scope, receive, send):
    msg = await receive()
    payload = msg.get("body") or b"{}"
    await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/json")]})
    await send({"type": "http.response.body", "body": payload})


class HostingTests(unittest.IsolatedAsyncioTestCase):
    async def test_public_sample_only(self):
        app = HostedGuard(echo, [URL])
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            self.assertEqual((await c.get("/health")).json()["hosted_mode"], "sample")
            self.assertEqual((await c.post("/find", json={"mode": "sample", "query": "x"})).status_code, 200)
            self.assertEqual((await c.post("/find", json={"query": "x"})).status_code, 403)
            self.assertEqual((await c.post("/inspect", json={"url": URL})).status_code, 200)
            self.assertEqual((await c.post("/inspect", json={"url": "http://127.0.0.1"})).status_code, 403)
            self.assertEqual((await c.post("/open", json={"url": ["bad"]})).status_code, 403)
            self.assertEqual((await c.post("/find", json={"mode": "sample", "contract": "agent-search/1"})).status_code, 403)
            self.assertEqual((await c.post("/find", json={"mode": "sample", "query": "x"*9000})).status_code, 413)
            self.assertEqual((await c.post("/find", content="not-json")).status_code, 415)

    async def test_private_limits(self):
        with self.assertRaises(ValueError):
            HostedGuard(echo, [URL], mode="private")
        app = HostedGuard(echo, [URL], mode="private", password="example-test-password", live_daily=1)
        auth = {"Authorization": "Basic " + base64.b64encode(b"sift:example-test-password").decode()}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            self.assertEqual((await c.get("/health")).status_code, 200)
            self.assertEqual((await c.get("/")).status_code, 401)
            self.assertEqual((await c.post("/find", json={"query": "x"})).status_code, 401)
            self.assertEqual((await c.post("/find", headers=auth, json={"query": "x", "account": {}})).status_code, 403)
            self.assertEqual((await c.post("/find", headers=auth, json={"query": "x"})).status_code, 200)
            self.assertEqual((await c.post("/find", headers=auth, json={"query": "x"})).status_code, 429)
            self.assertEqual((await c.post("/find", headers=auth, json={"query": "x", "mode": "sample"})).status_code, 200)

    async def test_minute_cap(self):
        app = HostedGuard(echo, [URL], per_minute=1)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            self.assertEqual((await c.post("/find", json={"mode": "sample"})).status_code, 200)
            self.assertEqual((await c.post("/find", json={"mode": "sample"})).status_code, 429)
