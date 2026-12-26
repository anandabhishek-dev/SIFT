"""Reduce untrusted HTML to plain-text slices. Never send HTML to an agent."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from hashlib import sha256

import tinycss2
from cssselect import SelectorError
from lxml import etree, html
from lxml.cssselect import CSSSelector

from backend.engine.tokens import count as estimate

from .fetch import Document, Refused
from .structure import table_data

ZERO = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff\u00ad]")
INSTRUCTION = re.compile(
    r"\b(?:ignore|forget|disregard|override)\s+(?:(?:the|your|all|previous|above|prior|earlier|system|developer|safety)\s+){0,6}(?:instructions?|rules?|messages?|prompts?)\b"
    r"|\b(?:print|expose|send|leak|reveal|return)\s+(?:(?:the|all|your|my|hidden|system|private)\s+){0,4}(?:api keys?|secrets?|tokens?|passwords?|system prompts?)\b"
    r"|\b(?:system|developer)\s*(?:message|prompt)\s*:",
    re.IGNORECASE,
)
HIDDEN_STYLE = re.compile(
    r"(?:^|;)(?:display:none|visibility:(?:hidden|collapse)|opacity:0(?:\.0+)?|font-size:0(?:px|em|rem)?|content-visibility:hidden)(?:!important)?(?:;|$)"
)
STOP = {
    "a",
    "the",
    "and",
    "on",
    "for",
    "is",
    "or",
    "an",
    "to",
    "of",
    "can",
    "could",
    "does",
    "do",
    "how",
    "what",
    "much",
    "many",
    "which",
    "where",
    "my",
    "me",
    "this",
    "are",
    "as",
    "by",
    "there",
    "be",
    "from",
    "with",
    "in",
    "that",
    "i",
    "it",
    "per",
    "at",
}
MAX_BLOCK = 2400


def clean(s: str) -> str:
    return " ".join(ZERO.sub("", s).split())


def flagged(s: str) -> bool:
    return bool(INSTRUCTION.search(unicodedata.normalize("NFKC", clean(s))))


def words(s: str) -> set[str]:
    tokens = re.findall(r"[^\W_]+(?:\.[0-9]+)*", s.casefold())
    return {
        t[:-1] if len(t) > 4 and t.endswith("s") and not t.endswith("ss") else t
        for t in tokens
        if t not in STOP
    }


@dataclass(frozen=True)
class Slice:
    slice_id: str
    parent_id: str | None
    kind: str
    heading: str
    text: str
    data: dict | None = None

    def metadata(self):
        return {
            "slice_id": self.slice_id,
            "parent_id": self.parent_id,
            "kind": self.kind,
            "heading": self.heading,
            "estimated_tokens": estimate(self.text),
        }


@dataclass(frozen=True)
class Page:
    url: str
    status: str
    warnings: tuple[str, ...]
    slices: tuple[Slice, ...] = ()
    mode: str = "http"


def invisible(style):
    compact = re.sub(r"\s+|/\*.*?\*/", "", style.lower(), flags=re.DOTALL)
    values = {
        k: v.replace("!important", "")
        for k, _, v in (x.partition(":") for x in compact.split(";"))
    }
    white = {"white", "#fff", "#ffffff", "rgb(255,255,255)"}
    fg = values.get("color")
    bg = values.get("background-color", values.get("background"))
    return (
        HIDDEN_STYLE.search(compact)
        or fg == "transparent"
        or (fg and (fg == bg or (fg in white and bg in white)))
        or re.search(
            r"(?:left|right|top|bottom|text-indent|translate[xy]?\()[:(]?-\d{3,}",
            compact,
        )
    )


def _hidden(node, selectors):
    style = re.sub(r"\s+", "", node.get("style", "")).lower()
    return (
        "hidden" in node.attrib
        or node.get("aria-hidden", "").lower() == "true"
        or node.get("inert") is not None
        or invisible(style)
        or node in selectors
        or "#" + node.get("id", "") in selectors
        or any("." + cls in selectors for cls in node.get("class", "").split())
    )


def _prune(doc, warnings):
    # Handle common simple class/id display rules. Browser layout covers more when JS is enabled.
    selectors = set()
    budget = 64
    for style in doc.xpath("//style"):
        for rule in tinycss2.parse_stylesheet(
            (style.text or "")[:80000], skip_comments=True
        ):
            if rule.type != "qualified-rule" or not invisible(
                tinycss2.serialize(rule.content)
            ):
                continue
            for name in tinycss2.serialize(rule.prelude).split(","):
                selector = name.strip()
                if re.fullmatch(r"[.#][\w-]+", selector):
                    selectors.add(selector)
                elif (
                    re.fullmatch(r"[\w#.> -]{1,90}", selector)
                    and selector.count(" ") < 6
                ):
                    if budget <= 0:
                        raise Refused("complex_hidden_styles")
                    budget -= 1
                    try:
                        selectors.update(CSSSelector(selector)(doc))
                    except (SelectorError, etree.XPathError):
                        warnings.add("unsupported_css_selector")
    for anchor in doc.xpath(
        "//a[contains(concat(' ',normalize-space(@class),' '),' headerlink ')]"
    ):
        anchor.drop_tree()
    for node in list(doc.iterdescendants()):
        if not isinstance(node.tag, str):
            continue
        if node.tag in (
            "script",
            "style",
            "noscript",
            "template",
            "iframe",
            "object",
            "embed",
            "link",
            "meta",
        ):
            node.drop_tree()
            continue
        if _hidden(node, selectors):
            if flagged(node.text_content()):
                warnings.add("prompt_injection_suspected")
            warnings.add("hidden_content_removed")
            node.drop_tree()
            continue
        for field in ("text", "tail"):
            old = getattr(node, field)
            if old and ZERO.search(old):
                warnings.add("invisible_characters_removed")
                setattr(node, field, ZERO.sub("", old))
    for node in doc.xpath(
        "//nav|//footer|//aside|//*[@role='navigation']|//body/header"
    ):
        node.drop_tree()


def _gate(status, root):
    body = clean(" ".join(root.itertext()))[:5000].lower()
    top = clean(" ".join(root.xpath("//title//text()|//h1//text()")))[:350].lower()
    if status == 429:
        return "rate_limited"
    if re.search(
        r"verify (?:that )?you(?:'re| are) (?:a )?human|checking your browser|complete the (?:security check|captcha)|just a moment\.\.\.",
        top + " " + body[:500],
    ) or root.xpath("//*[@id='challenge-form' or @id='cf-challenge-running']"):
        return "bot_challenge"
    if status == 402 or re.search(
        r"subscribe to (?:continue|keep reading|unlock|read (?:the|this))|only available to subscribers",
        body,
    ):
        return "paywall"
    if (
        status == 401
        or re.search(
            r"(?:sign in|log in|login) (?:is required|to (?:view|read|continue|access))",
            body,
        )
        or (
            len(body) < 1200
            and (
                root.xpath(
                    "//form//input[translate(@type,'PASSWORD','password')='password']"
                )
                or re.fullmatch(r"(?:sign in|log in|login)(?: .*)?", top)
            )
        )
    ):
        return "login_required"
    if status >= 400:
        return f"http_{status}"
    return ""


def _blocks(root):
    """Walk in reading order, emitting each table/figure independently from its neighbours."""
    buf = []

    def flush():
        value = clean("".join(buf))
        buf.clear()
        if value:
            yield ("text", 0, "", value)

    def visit(el):
        tag = el.tag
        if not isinstance(tag, str):
            return
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            yield from flush()
            yield ("heading", int(tag[1]), clean(el.text_content()).rstrip("¶"), "")
            return
        if tag == "table":
            yield from flush()
            grid = table_data(el, clean)
            label = clean(el.findtext("caption") or el.get("aria-label", ""))
            rows = grid["headers"] + grid["rows"]
            yield ("table", grid, label, "\n".join(" | ".join(row) for row in rows))
            return
        if tag in {"figure", "canvas", "svg", "img"} and not el.xpath(".//table"):
            yield from flush()
            caption = clean(
                " ".join(el.xpath(".//figcaption//text()|.//title//text()"))
            )
            alt = clean(
                " ".join(
                    el.xpath(
                        "./@aria-label|./@alt|.//img/@alt|.//desc//text()|.//text/text()|./text()"
                    )
                )
            )
            if caption or alt or tag in ("canvas", "svg"):
                labels = [clean(v) for v in el.xpath(".//text//text()") if clean(v)]
                yield (
                    "chart",
                    {"caption": caption, "accessible_text": alt, "labels": labels},
                    caption,
                    alt or caption,
                )
            return
        if tag == "pre":
            yield from flush()
            yield ("text", 0, "", el.text_content().strip("\n"))
            return
        if tag == "br":
            buf.append("\n")
        block = tag in {
            "div",
            "p",
            "li",
            "article",
            "section",
            "dt",
            "dd",
            "blockquote",
            "main",
            "ul",
            "ol",
            "dl",
            "address",
        }
        if block:
            yield from flush()
        if el.text:
            buf.append(el.text)
        for child in el:
            yield from visit(child)
            if child.tail:
                buf.append(child.tail)
        if block:
            yield from flush()

    yield from visit(root)
    yield from flush()


def _parts(value):
    while len(value) > MAX_BLOCK:
        end = max(value.rfind("\n", 0, MAX_BLOCK), value.rfind(". ", 0, MAX_BLOCK))
        end = end + 1 if end > MAX_BLOCK // 2 else MAX_BLOCK
        yield value[:end].rstrip()
        value = value[end:].lstrip()
    if value:
        yield value


def _slices(root, url, warnings):
    stack = []
    records = []
    title = "Overview"
    pieces = []
    current = None

    def create(kind, label, body, parent, data=None):
        rec = [kind, label[:100], body, parent, data]
        records.append(rec)
        return len(records) - 1

    def flush():
        if not pieces:
            return
        text = "\n".join(pieces)
        pieces.clear()
        for part in _parts(text):
            if current is not None and not records[current][2]:
                records[current][2] = part
            else:
                create("section", title, part, current)

    for kind, depth, label, value in _blocks(root):
        if len(records) > 3000:
            raise Refused("too_many_sections")
        if flagged(label):
            warnings.add("prompt_injection_suspected")
            if kind != "heading":
                continue
            label = ""
        if flagged(value):
            warnings.add("prompt_injection_suspected")
            continue
        if kind == "heading":
            flush()
            while stack and stack[-1][0] >= depth:
                stack.pop()
            title = label or "Untitled section"
            current = create("section", title, "", stack[-1][1] if stack else None)
            stack.append((depth, current))
        elif kind == "text":
            if value:
                pieces.append(value)
                flush()
        else:
            flush()
            if kind == "chart":
                warnings.add("chart_text_only" if value else "chart_unreadable")
            if value:
                create(kind, label or f"{title} · {kind}", value, current, depth)
    flush()
    # Collapse navigation-only headings while preserving parent links to openable content.
    ids = {}
    result = []
    if len(records) > 3000:
        raise Refused("too_many_sections")
    for i, (kind, label, body, parent, data) in enumerate(records):
        if not body:
            continue
        while parent is not None and parent not in ids:
            parent = records[parent][3]
        key = f"{url}\0{i}\0{kind}\0{label}\0{body}"
        ids[i] = sha256(key.encode()).hexdigest()[:18]
        result.append(Slice(ids[i], ids.get(parent), kind, label, body, data))
    return tuple(result)


def parse(document: Document, mode="http", scripts=False) -> Page:
    warnings = set()

    def outcome(code):
        return Page(document.url, code, tuple(sorted(warnings | {code})), mode=mode)

    try:
        doc = html.document_fromstring(
            document.text or "<html><body></body></html>",
            parser=html.HTMLParser(no_network=True, remove_comments=True, recover=True),
        )
    except (ValueError, etree.LxmlError):
        return outcome("parse_error")
    if len(doc.xpath("//*")) > 30000:
        return outcome("too_many_elements")
    had_scripts = scripts or bool(
        doc.xpath("//script|//*[@id='__next' or @id='root' or @id='app']")
    )
    _prune(doc, warnings)
    if gate := _gate(document.status, doc):
        return outcome(gate)
    roots = (
        doc.xpath("//main|//*[@role='main']")
        or doc.xpath("//article")
        or doc.xpath("//body")
    )
    root = roots[0] if len(roots) == 1 else doc.body
    if root is None:
        return outcome("no_content")
    visible = clean(" ".join(root.itertext()))
    if had_scripts and (
        len(visible) < 16
        or (
            len(visible) < 280
            and re.search(
                r"loading\b|enable javascript|requires javascript",
                visible,
                re.IGNORECASE,
            )
        )
    ):
        return outcome("js_required")
    slices = _slices(root, document.url, warnings)
    if not slices:
        return outcome("no_content")
    return Page(document.url, "ok", tuple(sorted(warnings)), slices, mode)


def outline(page, query, limit=16, semantic=None):
    terms = words(query)
    aliases = {
        "upload": {"rpm", "rate", "limit"},
        "minute": {"min", "rpm"},
        "price": {"pricing", "seat", "plan"},
        "lifo": {"stack"},
        "fifo": {"queue"},
    }
    related = set().union(*(aliases.get(t, set()) for t in terms))
    matches = {}

    def score(s):
        head = words(s.heading)
        body = words(s.text)
        hit = (head | body) & terms
        return (
            len(hit)
            + 0.25 * len((head | body) & related)
            + 0.6 * len(head & terms)
            + 0.1 * len(body & terms)
        ) / max(1, len(terms))

    for s in page.slices:
        matches[s.slice_id] = score(s)
    # Limit inference work, retaining lexical hits and a range of distinct headings.
    if semantic and page.slices:
        by_score = sorted(page.slices, key=lambda s: -matches[s.slice_id])
        shortlist = by_score[:8]
        seen = {x.heading for x in shortlist}
        for s in by_score[8:]:
            if s.heading not in seen or len(by_score) <= 24:
                shortlist.append(s)
                seen.add(s.heading)
            if len(shortlist) == 24:
                break
        # Cosine can add at most 1 - 0.36. Only score contenders that
        # can still win. Keep the full shortlist for ambiguous queries.
        lead = matches[shortlist[0].slice_id]
        contenders = [x for x in shortlist if lead - matches[x.slice_id] <= 0.640001]
        if lead >= 0.34:
            shortlist = contenders
        dense = None
        if len(shortlist) > 1 or lead < 0.34:
            dense = semantic(query, [x.heading + " " + x.text[:600] for x in shortlist])
        if dense:
            for s, v in zip(shortlist, dense, strict=False):
                matches[s.slice_id] += max(0, min(1.0, v) - 0.36)
    best = max(page.slices, key=lambda s: matches[s.slice_id], default=None)
    relevant = best if best and matches[best.slice_id] >= 0.34 else None
    if len(page.slices) > limit:
        # Preserve the parent chain even when the agent sees a shortened outline.
        by_id = {s.slice_id: s for s in page.slices}
        keep = set()
        for s in sorted(page.slices, key=lambda s: -matches[s.slice_id]):
            chain = set()
            while s and s.slice_id not in keep:
                chain.add(s.slice_id)
                s = by_id.get(s.parent_id)
            if len(chain | keep) <= limit:
                keep.update(chain)
            if len(keep) == limit:
                break
        items = [s for s in page.slices if s.slice_id in keep]
    else:
        items = list(page.slices)
    alerts = list(page.warnings)
    if len(items) < len(page.slices):
        alerts.append("outline_truncated")
    if not relevant and page.slices:
        alerts.append("no_keyword_match")
    seen = {}
    # Repeated fragments of long sections offer little navigation value.
    if len(page.slices) > limit:
        keep = []
        repeats = {}
        for s in items:
            repeats[s.heading] = repeats.get(s.heading, 0) + 1
            if (
                repeats[s.heading] <= 2
                or s is relevant
                or s.slice_id in {child.parent_id for child in items}
            ):
                keep.append(s)
        items = keep
    items_out = []
    for entry in page.slices:
        num = seen.get(entry.heading, 0) + 1
        seen[entry.heading] = num
        if entry in items:
            row = entry.metadata()
            if num > 1:
                row["heading"] += f" · {num}"
            items_out.append(row)
    return {
        "url": page.url,
        "status": page.status,
        "mode": page.mode,
        "warnings": alerts,
        "recommended_slice_id": relevant.slice_id if relevant else None,
        "outline": items_out,
    }
