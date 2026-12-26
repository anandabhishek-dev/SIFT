"""Fixed ABI. All buffers are owned by Python. No C-side allocation or I/O."""

import ctypes as c
import json
import re
import sys
from array import array
from datetime import date
from html import unescape
from pathlib import Path

base = Path(__file__).resolve().parents[2] / "native"
lib = c.CDLL(
    str(
        base
        / ("libsearchcore.dylib" if sys.platform == "darwin" else "libsearchcore.so")
    )
)
u32, size, string = c.c_uint32, c.c_size_t, c.c_char_p
COUNTERS = [
    "hidden",
    "comments",
    "instruction",
    "login",
    "password",
    "scripts",
    "links",
    "affiliate",
    "references",
    "code",
    "headings",
    "repeats",
    "units",
    "overflow",
]


class Meta(c.Structure):
    _fields_ = [
        ("title", c.c_char * 384),
        ("canonical", c.c_char * 2048),
        ("published", c.c_char * 96),
        ("updated", c.c_char * 96),
        *((x, u32) for x in COUNTERS),
        ("ld_offset", u32 * 8),
        ("ld_length", u32 * 8),
    ]


lib.scan.argtypes = [string, size, string, size, c.POINTER(Meta)]
lib.scan.restype = c.c_int
lib.simhash.argtypes = [string, size]
lib.simhash.restype = c.c_uint64
lib.distance64.argtypes = [c.c_uint64, c.c_uint64]
lib.distance64.restype = c.c_int
lib.bm25.argtypes = [
    c.POINTER(u32),
    size,
    c.POINTER(u32),
    size,
    size,
    c.POINTER(c.c_double),
]
lib.bm25.restype = c.c_int


def iso(value):
    if not isinstance(value, str) or not re.match(
        r"^\d{4}-\d\d-\d\d(?:$|[T ])", value.strip()
    ):
        return None
    try:
        return date.fromisoformat(value.strip()[:10]).isoformat()
    except ValueError:
        return None


def scan(text):
    data = text.replace("\0", "").encode()
    out = c.create_string_buffer(len(data) + 1)
    m = Meta()
    length = lib.scan(data, len(data), out, len(out), c.byref(m))
    if length < 0:
        raise ValueError("scan size")
    stats = {k: getattr(m, k) for k in COUNTERS}
    for k in ("title", "published", "updated", "canonical"):
        stats[k] = unescape(getattr(m, k).decode(errors="replace")).strip()
    for a, n in zip(m.ld_offset, m.ld_length, strict=False):
        if not n or n > 250000:
            continue
        try:
            obj = json.loads(data[a : a + n])
        except (ValueError, RecursionError):
            continue
        queue = obj if isinstance(obj, list) else [obj]
        for item in queue[:100]:
            if not isinstance(item, dict):
                continue
            graph = item.get("@graph")
            for node in [item] + graph[:100] if isinstance(graph, list) else [item]:
                if not isinstance(node, dict):
                    continue
                for k, key in (
                    ("published", "datePublished"),
                    ("updated", "dateModified"),
                ):
                    if not iso(stats[k]) and iso(node.get(key)):
                        stats[k] = iso(node[key])
    for k in ("published", "updated"):
        stats[k] = iso(stats[k])
    return out.raw[:length].decode(errors="replace"), stats


def fingerprint(text):
    raw = text.casefold().encode()
    return f"{lib.simhash(raw, len(raw)):016x}"


def distance(a, b):
    return lib.distance64(int(a, 16), int(b, 16))


TOKEN = re.compile(r"[\w]+(?:[.-][\w]+)*")


def bm25(query, docs):
    if not docs:
        return []
    vocabulary = {
        v: i + 1
        for i, v in enumerate(
            list(dict.fromkeys(TOKEN.findall(query.casefold())))[:256]
        )
    }
    ids = array("I")
    lengths = []
    for doc in docs:
        start = len(ids)
        ids.extend(vocabulary.get(x, 0) for x in TOKEN.findall(doc.casefold()))
        lengths.append(len(ids) - start)
    scores = (c.c_double * len(docs))()
    ptr = (u32 * len(ids)).from_buffer(ids)
    if lib.bm25(
        ptr, len(ids), (u32 * len(docs))(*lengths), len(docs), len(vocabulary), scores
    ):
        raise ValueError("bad token input")
    return list(scores)
