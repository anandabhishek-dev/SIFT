"""Optional bounded rendering for explicitly selected public documentation hosts."""

from __future__ import annotations

import os
from contextlib import suppress
from urllib.parse import urlsplit

from .fetch import LIMIT, Document, Refused, fetch


def render(document: Document, *, loader=fetch) -> Document:
    allowed = {
        s.strip().lower()
        for s in os.getenv("INSPECT_JS_HOSTS", "").split(",")
        if s.strip()
    }
    origin = urlsplit(document.url)
    host = (origin.hostname or "").lower()
    if origin.scheme != "https" or (host not in allowed and not host.endswith(".sites.hack.produck.dev")):
        raise Refused("js_required")
    try:
        from playwright.sync_api import TimeoutError as BrowserTimeout
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        raise Refused("renderer_missing") from e
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                executable_path=os.getenv("INSPECT_CHROMIUM") or None,
                chromium_sandbox=True,
                timeout=5500,
                args=[
                    "--disable-background-networking",
                    "--dns-prefetch-disable",
                    "--disable-quic",
                    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
                    "--host-resolver-rules=MAP * ~NOTFOUND",
                ],
            )
            try:
                context = browser.new_context(
                    service_workers="block", accept_downloads=False
                )
                context.route_web_socket("**/*", lambda ws: ws.close())
                count = 0
                remaining = 4_000_000

                def serve(route):
                    nonlocal count, remaining
                    req = route.request
                    parsed = urlsplit(req.url)
                    if req.method != "GET" or (origin.scheme, origin.netloc) != (
                        parsed.scheme,
                        parsed.netloc,
                    ):
                        return route.abort()
                    if count == 0 and req.resource_type == "document":
                        count += 1
                        return route.fulfill(
                            status=200,
                            body=document.text,
                            content_type="text/html; charset=utf-8",
                            headers={
                                "Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; object-src 'none'; worker-src 'none'; frame-src 'none'; form-action 'none'; base-uri 'none'"
                            },
                        )
                    if (
                        count >= 16
                        or remaining <= 0
                        or req.resource_type
                        not in ("script", "stylesheet", "xhr", "fetch")
                    ):
                        return route.abort()
                    count += 1
                    try:
                        resource = loader(req.url, asset=True, seconds=2)
                        remaining -= len(resource.text.encode())
                        if resource.status != 200 or remaining < 0:
                            return route.abort()
                        return route.fulfill(
                            status=200, body=resource.text, content_type=resource.mime
                        )
                    except Refused:
                        return route.abort()

                context.route("**/*", serve)
                page = context.new_page()
                page.goto(document.url, wait_until="domcontentloaded", timeout=5500)
                with suppress(BrowserTimeout):
                    page.wait_for_function(
                        "document.body && document.body.innerText.trim().length > 32",
                        timeout=1400,
                    )
                markup = page.evaluate("""() => {
                    for (const node of document.body.querySelectorAll('*')) {
                        const css = getComputedStyle(node);
                        const bounds = node.getBoundingClientRect();
                        if(css.display==='none'||css.visibility==='hidden'||css.opacity==='0'||
                           css.fontSize==='0px'||css.color===css.backgroundColor||
                           bounds.right < -50 || bounds.bottom < -50) node.hidden=true;
                    }
                    return document.documentElement.outerHTML;
                }""")
                if len(markup.encode()) > LIMIT:
                    raise Refused("too_large")
                return Document(document.url, markup)
            finally:
                browser.close()
    except Refused:
        raise
    except Exception as exc:
        raise Refused("render_failed") from exc
