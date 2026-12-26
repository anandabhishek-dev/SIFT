"""Bounded public HTML reads. Recheck DNS and pin the connection at each redirect."""

from __future__ import annotations

import asyncio
import ipaddress
import json
import re
import socket
import time
from dataclasses import dataclass
from urllib.parse import parse_qsl, quote_plus, urlencode, urljoin, urlparse, urlunparse

import httpx
from lxml import html as lxml_html

LIMIT = 25_000_000
REDIRECTS = {301, 302, 303, 307, 308}
_CONTACT_UA = "SIFT/1.0 (+https://github.com/anandabhishek-dev/HackTheFlame-Search; zeroabstraction58@gmail.com)"
_SEC_UA = "SIFT HackTheFlame zeroabstraction58@gmail.com"
_BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


def _ua_for_host(host: str, browser_fallback: bool = False) -> str:
    low = (host or "").lower()
    if low == "sec.gov" or low.endswith(".sec.gov"):
        return _SEC_UA
    if browser_fallback and not low.endswith(("wikipedia.org", "wikimedia.org", "wikidata.org", "wiktionary.org")):
        return _BROWSER_UA
    return _CONTACT_UA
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


async def _login_cookies(
    client: httpx.AsyncClient,
    login_url: str,
    target_host: str,
    account: dict[str, str],
) -> dict[str, str]:
    """Attempt bounded same-host form/JSON login using supplied benchmark account."""
    parsed_login = httpx.URL(canonical(login_url))
    login_host = parsed_login.raw_host.decode()
    if login_host != target_host:
        return {}
    ip = await asyncio.to_thread(
        public_address, login_host, 443 if parsed_login.scheme == "https" else 80
    )
    cookies: dict[str, str] = {}
    if raw_cookie := (account.get("cookie") or "").strip():
        for part in raw_cookie.split(";"):
            k, _, v = part.strip().partition("=")
            if k:
                cookies[k.strip()] = v.strip()

    headers = {
        "Host": parsed_login.netloc.decode(),
        "User-Agent": "Sift-Research/1.0",
        "Accept": "text/html,application/xhtml+xml,application/json",
    }
    get_resp = await client.get(
        parsed_login.copy_with(host=ip),
        headers=headers,
        cookies=cookies,
        extensions={"sni_hostname": login_host},
    )
    for k, v in get_resp.cookies.items():
        cookies[k] = v

    username = account.get("username") or ""
    password = account.get("password") or ""
    if not (username and password):
        return cookies

    action_url = login_url
    form_data: dict[str, str] = {}
    user_field = "username"
    pass_field = "password"
    is_html_form = False

    if "html" in (get_resp.headers.get("content-type") or "").lower() and get_resp.text:
        try:
            doc = lxml_html.fromstring(get_resp.text)
            forms = doc.xpath("//form")
            if forms:
                is_html_form = True
                form = forms[0]
                if action := (form.get("action") or "").strip():
                    action_url = canonical(urljoin(login_url, action))
                for inp in form.xpath(".//input[@name]"):
                    name = inp.get("name", "").strip()
                    itype = (inp.get("type") or "text").strip().lower()
                    if not name:
                        continue
                    if itype == "password":
                        pass_field = name
                    elif itype in ("email", "text") and (
                        "user" in name.lower()
                        or "email" in name.lower()
                        or "login" in name.lower()
                        or user_field == "username"
                    ):
                        user_field = name
                    elif itype == "hidden":
                        form_data[name] = inp.get("value") or ""
        except Exception:
            pass

    parsed_action = httpx.URL(action_url)
    action_host = parsed_action.raw_host.decode()
    if action_host != target_host:
        return cookies
    action_ip = await asyncio.to_thread(
        public_address, action_host, 443 if parsed_action.scheme == "https" else 80
    )
    action_headers = {
        "Host": parsed_action.netloc.decode(),
        "User-Agent": "Sift-Research/1.0",
    }
    form_data[user_field] = username
    form_data[pass_field] = password

    if is_html_form:
        post_resp = await client.post(
            parsed_action.copy_with(host=action_ip),
            headers=action_headers,
            data=form_data,
            cookies=cookies,
            extensions={"sni_hostname": action_host},
        )
    else:
        post_resp = await client.post(
            parsed_action.copy_with(host=action_ip),
            headers=action_headers,
            json={"username": username, "password": password},
            cookies=cookies,
            extensions={"sni_hostname": action_host},
        )
    for k, v in post_resp.cookies.items():
        cookies[k] = v
    return cookies


def _looks_like_login_gate(status: int, text: str) -> bool:
    if status in (401, 403):
        return True
    low = text[:4000].lower()
    return bool(
        re.search(
            r"(?:sign in|log in|login) (?:is required|to (?:view|read|continue|access))|<input[^>]+type=['\"]?password",
            low,
        )
    )


async def fetch_source(
    search_url: str,
    query: str,
    account: dict[str, str] | None = None,
    transport=None,
) -> list[dict[str, str | None]]:
    """Query a benchmark-provided test-site search endpoint (JSON or HTML)."""
    current = canonical(search_url)
    parsed_src = urlparse(current)
    if "{query}" in current:
        target_url = current.replace("{query}", quote_plus(query))
    else:
        params = dict(parse_qsl(parsed_src.query, keep_blank_values=True))
        params["q"] = query
        target_url = urlunparse(parsed_src._replace(query=urlencode(params)))

    parsed = httpx.URL(target_url)
    host = parsed.raw_host.decode()
    ip = await asyncio.to_thread(
        public_address, host, 443 if parsed.scheme == "https" else 80
    )
    headers = {
        "Host": parsed.netloc.decode(),
        "User-Agent": "Sift-Research/1.0",
        "Accept": "application/json, text/html,application/xhtml+xml",
    }
    if account and (raw_cookie := (account.get("cookie") or "").strip()):
        headers["Cookie"] = raw_cookie

    async with httpx.AsyncClient(
        trust_env=False, timeout=6.0, follow_redirects=False, transport=transport
    ) as client:
        resp = await client.get(
            parsed.copy_with(host=ip),
            headers=headers,
            extensions={"sni_hostname": host},
        )
        if resp.status_code in (400, 404, 405):
            parsed_post = httpx.URL(current)
            resp = await client.post(
                parsed_post.copy_with(host=ip),
                headers=headers,
                json={"query": query, "q": query},
                extensions={"sni_hostname": host},
            )
        if resp.status_code in (401, 403) and account and account.get("login_url"):
            cookies = await _login_cookies(client, account["login_url"], host, account)
            if cookies:
                resp = await client.get(
                    parsed.copy_with(host=ip),
                    headers=headers,
                    cookies=cookies,
                    extensions={"sni_hostname": host},
                )
        if resp.status_code >= 400:
            return []

        ctype = (resp.headers.get("content-type") or "").lower()
        body_text = resp.text or ""
        out: list[dict[str, str | None]] = []
        seen: set[str] = set()

        def add_item(raw_url: str, title: str = "", snippet: str = "", date_val: str | None = None):
            resolved = urljoin(current, (raw_url or "").strip())
            try:
                norm = canonical(resolved)
            except Refused:
                return
            if norm in seen:
                return
            seen.add(norm)
            out.append(
                {
                    "url": norm,
                    "title": (title or norm).strip(),
                    "snippet": (snippet or "").strip(),
                    "published_date": date_val,
                }
            )

        if "json" in ctype or body_text.lstrip().startswith(("{", "[")):
            try:
                payload = json.loads(body_text)
                items = (
                    payload
                    if isinstance(payload, list)
                    else (
                        payload.get("results")
                        or payload.get("items")
                        or payload.get("hits")
                        or payload.get("pages")
                        or payload.get("urls")
                        or []
                    )
                )
                if isinstance(items, list):
                    for entry in items:
                        if isinstance(entry, str):
                            add_item(entry)
                        elif isinstance(entry, dict):
                            u = entry.get("url") or entry.get("href") or entry.get("link") or ""
                            t = entry.get("title") or entry.get("name") or ""
                            s = entry.get("snippet") or entry.get("description") or entry.get("summary") or entry.get("why") or ""
                            d = entry.get("date") or entry.get("published_date") or entry.get("updated")
                            add_item(str(u), str(t), str(s), str(d) if d else None)
                    if out:
                        return out
            except ValueError:
                pass

        try:
            doc = lxml_html.fromstring(body_text)
            for a in doc.xpath("//a[@href]"):
                href = (a.get("href") or "").strip()
                if not href or href.startswith("#"):
                    continue
                resolved = urljoin(current, href)
                if resolved.rstrip("/") == current.rstrip("/"):
                    continue
                title = " ".join((a.text_content() or "").split())
                parent = a.getparent()
                snippet = " ".join((parent.text_content() or "").split()) if parent is not None else title
                add_item(resolved, title, snippet)
        except Exception:
            pass
        return out


async def download(
    url: str,
    etag=None,
    transport=None,
    account: dict[str, str] | None = None,
    total_timeout: float = 6.5,
):
    """Asynchronous page probes. Only send validators and account auth to the original target."""

    origin_host = httpx.URL(canonical(url)).raw_host.decode()
    hop_timeout = min(12.0, max(3.5, total_timeout * 0.6))

    async def run(cookies_jar: dict[str, str] | None = None, browser_fallback: bool = False):
        current = canonical(url)
        for hop in range(4):
            parsed = httpx.URL(current)
            host = parsed.raw_host.decode()
            ip = await asyncio.to_thread(
                public_address, host, 443 if parsed.scheme == "https" else 80
            )
            headers = {
                "Host": parsed.netloc.decode(),
                "User-Agent": _ua_for_host(host, browser_fallback=browser_fallback),
                "Accept": "text/html,application/xhtml+xml,application/pdf,text/plain,text/markdown",
                "Accept-Language": "en-US,en;q=0.9",
            }
            if not hop and etag:
                headers["If-None-Match"] = etag
            req_cookies: dict[str, str] = {}
            if account and host == origin_host:
                if raw_cookie := (account.get("cookie") or "").strip():
                    for part in raw_cookie.split(";"):
                        k, _, v = part.strip().partition("=")
                        if k:
                            req_cookies[k.strip()] = v.strip()
                if cookies_jar:
                    req_cookies.update(cookies_jar)
            async with (
                httpx.AsyncClient(
                    trust_env=False,
                    timeout=hop_timeout,
                    cookies=req_cookies or None,
                    transport=transport,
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
                    "text/plain",
                    "text/markdown",
                }:
                    if r.status_code >= 400:
                        return Document(current, "", r.status_code)
                    raise Refused("unsupported_content_type")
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

    async def run_with_auth():
        doc = await run()
        if (
            account
            and account.get("login_url")
            and account.get("username")
            and account.get("password")
            and doc.mime != "application/pdf"
            and _looks_like_login_gate(doc.status, doc.text)
        ):
            async with httpx.AsyncClient(
                trust_env=False, timeout=5.0, follow_redirects=False, transport=transport
            ) as client:
                cookies = await _login_cookies(client, account["login_url"], origin_host, account)
            if cookies:
                doc = await run(cookies)
        return doc

    try:
        return await asyncio.wait_for(run_with_auth(), total_timeout)
    except (TimeoutError, httpx.TimeoutException) as exc:
        raise Refused("timeout") from exc
    except (httpx.HTTPError, OSError, ValueError, UnicodeError) as exc:
        raise Refused("fetch_failed") from exc
