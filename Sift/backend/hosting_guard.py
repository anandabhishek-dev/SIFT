"""Small, fail-closed ASGI boundary for a single-worker hosted demonstration."""
import base64
import binascii
import hmac
import json
import time
from collections import deque
from datetime import timezone, datetime

API = {"/find", "/inspect", "/open"}
MAX_BODY = 8192


async def reply(send, status, detail, headers=()):
    payload = json.dumps(detail, separators=(",", ":")).encode()
    await send({"type": "http.response.start", "status": status, "headers": [
        (b"content-type", b"application/json"), (b"cache-control", b"no-store"),
        (b"x-content-type-options", b"nosniff"), *headers,
    ]})
    await send({"type": "http.response.body", "body": payload})


class HostedGuard:
    def __init__(self, app, sample_urls, *, mode="sample", password="", per_minute=30, live_daily=30):
        if mode not in {"sample", "private"}:
            raise ValueError("SIFT_HOSTED_MODE must be sample or private")
        if mode == "private" and (len(password) < 16 or not password.isascii()):
            raise ValueError("Set a strong ASCII SIFT_DEMO_PASSWORD (16+ characters)")
        self.app, self.sample_urls, self.mode = app, frozenset(sample_urls), mode
        self.expected = ("sift:" + password).encode()
        self.limit, self.daily_limit = per_minute, live_daily
        self.requests = deque()
        self.day = None
        self.daily = 0
        self.active = 0

    def authorised(self, headers):
        auth = headers.get(b"authorization", b"").split(b" ", 1)
        if len(auth) != 2 or auth[0].lower() != b"basic":
            return False
        try:
            return hmac.compare_digest(base64.b64decode(auth[1], validate=True), self.expected)
        except (ValueError, binascii.Error):
            return False

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        if scope["type"] != "http":
            return
        method, path = scope["method"], scope["path"]
        headers = dict(scope["headers"])

        if method == "GET" and path == "/health":
            return await reply(send, 200, {"status": "ok", "hosted_mode": self.mode})
        if self.mode == "private" and not self.authorised(headers):
            return await reply(send, 401, {"detail": "Login required"}, [
                (b"www-authenticate", b'Basic realm="SIFT demo", charset="UTF-8"'),
            ])
        if method in {"GET", "HEAD"}:
            return await self.app(scope, receive, send)
        if method != "POST" or path not in API:
            return await reply(send, 405, {"detail": "Method not allowed"})

        if headers.get(b"content-type", b"").split(b";")[0].strip().lower() != b"application/json":
            return await reply(send, 415, {"detail": "Expected application/json"})
        if headers.get(b"content-encoding", b"identity").lower() != b"identity":
            return await reply(send, 415, {"detail": "Compressed requests not accepted"})
        # Read no more than MAX_BODY, including when transfer encoding is chunked.
        body = bytearray()
        while True:
            msg = await receive()
            if msg["type"] == "http.disconnect":
                return
            if len(body) + len(msg.get("body", b"")) > MAX_BODY:
                return await reply(send, 413, {"detail": "Request too large"})
            body.extend(msg.get("body", b""))
            if not msg.get("more_body", False):
                break
        try:
            data = json.loads(body)
        except (ValueError, UnicodeError):
            return await reply(send, 400, {"detail": "Invalid JSON"})
        if not isinstance(data, dict):
            return await reply(send, 400, {"detail": "Expected JSON object"})
        if {"contract", "account", "source"} & data.keys():
            return await reply(send, 403, {"detail": "Benchmark and account requests are disabled on the hosted demo"})
        live = (data.get("mode", "live") != "sample") if path == "/find" else (
            not isinstance(data.get("url"), str) or data.get("url") not in self.sample_urls
        )
        if self.mode == "sample" and live:
            return await reply(send, 403, {"detail": "Hosted public demo uses sample data only"})
        now = time.monotonic()
        while self.requests and self.requests[0] <= now - 60:
            self.requests.popleft()
        day = datetime.now(timezone.utc).date()
        if day != self.day:
            self.day, self.daily = day, 0
        if len(self.requests) >= self.limit or self.active >= 2 or (live and self.daily >= self.daily_limit):
            return await reply(send, 429, {"detail": "Demo request limit reached. Try again later."}, [(b"retry-after", b"60")])
        self.requests.append(now)
        if live:
            self.daily += 1
        self.active += 1
        delivered = False

        async def replay():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        try:
            await self.app(scope, replay, send)
        finally:
            self.active -= 1
