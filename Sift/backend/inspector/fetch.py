"""Bounded public HTML reads. Recheck DNS and pin the connection at each redirect."""

from __future__ import annotations

import ipaddress
import re
import socket
import time
from dataclasses import dataclass
from urllib.parse import urljoin

import httpx

LIMIT = 2_000_000
REDIRECTS = {301, 302, 303, 307, 308}
# Translation/tunnelling prefixes can conceal IPv4 targets.
TRANSITION = tuple(
    map(
        ipaddress.ip_network,
        ("64:ff9b::/96", "64:ff9b:1::/48", "2002::/16", "2001::/32", "::ffff:0:0/96"),
    )
)


class Refused(Exception):
    """Controlled outcome safe to expose through the API."""


@dataclass(frozen=True)
class Document:
    url: str
    text: str
    status: int = 200
    mime: str = "text/html"
    etag: str | None = None
    binary: bytes = b""


def canonical(value: str) -> str:
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 2048
        or re.search(r"[\x00-\x20\\\x7f]", value)
    ):
        raise Refused("invalid_url")
    try:
        url = httpx.URL(value).copy_with(fragment=None)
        host = url.raw_host.decode()
        if (
            url.scheme not in ("https", "http")
            or not host
            or url.userinfo
            or "%" in host
            or url.port is not None
        ):
            raise Refused("invalid_url")
        if (
            host.rstrip(".").endswith(
                (".localhost", ".local", ".internal", ".home.arpa")
            )
            or host.rstrip(".") == "localhost"
        ):
            raise Refused("non_public_host")
        if not re.fullmatch(r"[a-zA-Z0-9.:-]+", host):
            raise Refused("invalid_url")
        return str(url)
    except (ValueError, UnicodeError, httpx.InvalidURL) as exc:
        raise Refused("invalid_url") from exc


def public_address(host: str, port: int) -> str:
    try:
        addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as exc:
        raise Refused("dns_error") from exc
    if not addresses:
        raise Refused("dns_error")
    ips = [ipaddress.ip_address(row[4][0]) for row in addresses]
    for ip in ips:
        if (
            not ip.is_global
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_unspecified
            or any(ip in prefix for prefix in TRANSITION)
        ):
            raise Refused("non_public_host")
    return str(min(ips, key=lambda ip: ip.version))


def fetch(
    url: str, *, seconds: float = 7.0, asset: bool = False, transport=None
) -> Document:
    deadline = time.monotonic() + seconds
    seen = set()
    current = canonical(url)
    headers = {
        "Accept-Encoding": "identity",
        "User-Agent": "FlameInspector/0.1",
        "Accept": "*/*" if asset else "text/html,application/xhtml+xml",
    }
    try:
        for _ in range(4):
            if current in seen:
                raise Refused("redirect_loop")
            seen.add(current)
            parsed = httpx.URL(current)
            host = parsed.raw_host.decode()
            ip = public_address(host, 443 if parsed.scheme == "https" else 80)
            target = parsed.copy_with(host=ip)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise Refused("timeout")
            # A new client per hop avoids cookie carry-over and TLS connection reuse across hosts.
            with (
                httpx.Client(
                    trust_env=False,
                    follow_redirects=False,
                    timeout=min(remaining, 4.5),
                    transport=transport,
                ) as client,
                client.stream(
                    "GET",
                    target,
                    headers={**headers, "Host": parsed.netloc.decode()},
                    extensions={"sni_hostname": host},
                ) as r,
            ):
                if r.status_code in REDIRECTS:
                    if asset or not r.headers.get("location"):
                        raise Refused("redirect_blocked")
                    nxt = canonical(urljoin(current, r.headers["location"]))
                    if parsed.scheme == "https" and not nxt.startswith("https://"):
                        raise Refused("insecure_redirect")
                    current = nxt
                    continue
                if r.status_code >= 400 and r.status_code not in (
                    401,
                    402,
                    403,
                    429,
                    503,
                ):
                    raise Refused(f"http_{r.status_code}")
                mime = (
                    r.headers.get("content-type", "").partition(";")[0].strip().lower()
                )
                if not asset and mime not in ("text/html", "application/xhtml+xml"):
                    if r.status_code >= 400:
                        return Document(current, "", r.status_code, mime)
                    raise Refused("non_html")
                if r.headers.get("content-encoding", "identity").lower() not in (
                    "identity",
                    "",
                ):
                    raise Refused("unsupported_encoding")
                length = r.headers.get("content-length", "")
                if length.isdigit() and (len(length) > 10 or int(length) > LIMIT):
                    raise Refused("too_large")
                data = bytearray()
                for chunk in r.iter_bytes(chunk_size=32768):
                    if time.monotonic() > deadline:
                        raise Refused("timeout")
                    if len(data) + len(chunk) > LIMIT:
                        raise Refused("too_large")
                    data.extend(chunk)
                encoding = r.charset_encoding or "utf-8"
                try:
                    body = data.decode(encoding, errors="replace")
                except (LookupError, ValueError):
                    body = data.decode("utf-8", errors="replace")
                return Document(current, body, r.status_code, mime)
        raise Refused("too_many_redirects")
    except httpx.TimeoutException as exc:
        raise Refused("timeout") from exc
    except (httpx.HTTPError, OSError, ValueError, UnicodeError) as exc:
        raise Refused("fetch_failed") from exc


async def download(url: str, etag=None, transport=None):
    """Asynchronous page probes. Only send validators to the original target."""
    import asyncio

    async def run():
        current = canonical(url)
        for hop in range(4):
            parsed = httpx.URL(current)
            host = parsed.raw_host.decode()
            ip = await asyncio.to_thread(
                public_address, host, 443 if parsed.scheme == "https" else 80
            )
            headers = {
                "Accept-Encoding": "identity",
                "Host": parsed.netloc.decode(),
                "User-Agent": "Sift-Research/1.0",
                "Accept": "text/html,application/xhtml+xml,application/pdf",
            }
            if not hop and etag:
                headers["If-None-Match"] = etag
            async with (
                httpx.AsyncClient(
                    trust_env=False, timeout=4, transport=transport
                ) as client,
                client.stream(
                    "GET",
                    parsed.copy_with(host=ip),
                    headers=headers,
                    extensions={"sni_hostname": host},
                ) as r,
            ):
                if r.status_code in REDIRECTS:
                    if not r.headers.get("location"):
                        raise Refused("redirect_blocked")
                    current = canonical(urljoin(current, r.headers["location"]))
                    if parsed.scheme == "https" and not current.startswith("https://"):
                        raise Refused("insecure_redirect")
                    continue
                if r.status_code == 304 and etag and not hop:
                    return Document(current, "", 304)
                if r.status_code not in (200, 401, 402, 403, 429, 503):
                    raise Refused(f"http_{r.status_code}")
                mime = r.headers.get("content-type", "").split(";")[0].strip().lower()
                if mime not in {
                    "text/html",
                    "application/xhtml+xml",
                    "application/pdf",
                }:
                    if r.status_code >= 400:
                        return Document(current, "", r.status_code)
                    raise Refused("unsupported_content_type")
                if r.headers.get("content-encoding", "identity").lower() not in (
                    "identity",
                    "",
                ):
                    raise Refused("unsupported_encoding")
                buf = bytearray()
                async for chunk in r.aiter_bytes(32768):
                    if len(buf) + len(chunk) > (
                        5_000_000 if mime == "application/pdf" else LIMIT
                    ):
                        raise Refused("too_large")
                    buf.extend(chunk)
                if mime == "application/pdf":
                    return Document(
                        current,
                        "",
                        r.status_code,
                        mime,
                        r.headers.get("etag"),
                        bytes(buf),
                    )
                try:
                    text = buf.decode(r.charset_encoding or "utf-8", "replace")
                except (LookupError, ValueError, TypeError):
                    text = buf.decode("utf-8", "replace")
                return Document(
                    current, text, r.status_code, mime, r.headers.get("etag")
                )
        raise Refused("too_many_redirects")

    try:
        return await asyncio.wait_for(run(), 7)
    except (TimeoutError, httpx.TimeoutException) as exc:
        raise Refused("timeout") from exc
    except (httpx.HTTPError, OSError, ValueError, UnicodeError) as exc:
        raise Refused("fetch_failed") from exc
