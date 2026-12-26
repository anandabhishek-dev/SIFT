"""SQLite owns snapshots. Redis holds expiring copies of small responses only."""

import asyncio
import json
import sqlite3
import time
import uuid
import zlib
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

from redis.exceptions import RedisError

from backend.inspector.fetch import Document
from backend.inspector.parse import Page, Slice

TTL = {"day": 1800, "week": 21600, "month": 172800, "year": 604800, "any": 604800}


def dump(o):
    return json.dumps(o, ensure_ascii=False, separators=(",", ":"))


def digest(x):
    return sha256(x.encode() if isinstance(x, str) else x).hexdigest()


class Store:
    """Called on the FastAPI event loop, with parsing/inference offloaded to workers."""

    def __init__(self, path, redis=None):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=2, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        PRAGMA journal_mode=WAL;
        PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY,v TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS pages(
          canonical_url TEXT PRIMARY KEY, final_url TEXT, raw BLOB, mime TEXT,
          http_status INTEGER, title TEXT, published TEXT, updated TEXT,
          simhash_64 TEXT, content_sha256 TEXT, etag TEXT, login_required INTEGER,
          status TEXT, metrics TEXT, warnings TEXT, outline TEXT, mode TEXT,
          full_tokens INTEGER, checked REAL, changed INTEGER, preview TEXT);
        CREATE TABLE IF NOT EXISTS slices(
          url TEXT REFERENCES pages(canonical_url) ON DELETE CASCADE, slice_id TEXT, body TEXT,
          PRIMARY KEY(url,slice_id));
        CREATE TABLE IF NOT EXISTS query_cache(
          key TEXT PRIMARY KEY, response TEXT, expires REAL, hit_count INTEGER DEFAULT 0);
        """)
        self.db.execute(
            "INSERT OR IGNORE INTO meta VALUES('epoch',?)", (uuid.uuid4().hex,)
        )
        self.db.commit()
        self.redis = redis
        self.retry = 0

    def epoch(self):
        return self.db.execute("SELECT v FROM meta WHERE k='epoch'").fetchone()[0]

    def roll(self):
        self.db.execute("UPDATE meta SET v=? WHERE k='epoch'", (uuid.uuid4().hex,))
        self.db.execute("DELETE FROM query_cache")

    async def hot(self, key, op, *args):
        if self.redis is None or self.retry > time.monotonic():
            return
        try:
            return await getattr(self.redis, op)("sift:" + key, *args)
        except (OSError, RedisError, ValueError, asyncio.TimeoutError):
            self.retry = time.monotonic() + 10

    async def get(self, key):
        raw = await self.hot(key, "get")
        now = time.time()
        if raw:
            try:
                expires, data = json.loads(raw)
                if expires > now:
                    return data, "L1"
            except (ValueError, TypeError):
                pass
        row = self.db.execute(
            "SELECT response,expires FROM query_cache WHERE key=? AND expires>?",
            (key, now),
        ).fetchone()
        if not row:
            return None, None
        with self.db:
            self.db.execute(
                "UPDATE query_cache SET hit_count=hit_count+1 WHERE key=?", (key,)
            )
        data = json.loads(row[0])
        await self.hot(key, "setex", max(1, int(row[1] - now)), dump([row[1], data]))
        return data, "L2"

    async def put(self, key, value, expires):
        now = time.time()
        if expires <= now:
            return
        with self.db:
            self.db.execute("DELETE FROM query_cache WHERE expires<=?", (now,))
            self.db.execute(
                "INSERT OR REPLACE INTO query_cache(key,response,expires) VALUES(?,?,?)",
                (key, dump(value), expires),
            )
        await self.hot(key, "setex", max(1, int(expires - now)), dump([expires, value]))

    def page(self, url):
        row = self.db.execute(
            """SELECT canonical_url as url, final_url,title,published,updated,
            status,simhash_64,content_sha256,etag,metrics,warnings,mode,full_tokens,checked,changed,preview
            FROM pages WHERE canonical_url=?""",
            (url,),
        ).fetchone()
        if row:
            out = dict(row)
            for k in ("metrics", "warnings"):
                out[k] = json.loads(out[k])
            return out

    def query_preview(self, row, query):
        """Include a matching late passage for long documents, without sending it to the agent."""
        if row["full_tokens"] < 600:
            return row["preview"]
        from backend.inspector.parse import words

        terms = words(query)
        missing = terms - words(row["preview"][:1800])
        if not missing:
            return row["preview"]
        docs = self.db.execute("SELECT body FROM slices WHERE url=?", (row["url"],))
        best = ""
        max_hits = 0
        for entry in docs:
            fields = json.loads(entry[0])
            text = fields["heading"] + " " + fields["text"]
            hits = len(words(text) & missing)
            if hits > max_hits:
                best = text
                max_hits = hits
                if hits == len(missing):
                    break
        if best:
            import re

            passages = []

            for term in sorted(missing):
                match = re.search(
                    re.escape(term), best, re.IGNORECASE
                )

                if match:
                    start = max(0, match.start() - 400)
                    end = min(len(best), match.end() + 600)
                    passages.append(best[start:end])

            evidence = " ".join(dict.fromkeys(passages))

            return (
                evidence[:3000] + " " + row["preview"]
                if evidence
                else best[:1400] + " " + row["preview"]
            )

        return row["preview"]

    def original(self, url):
        r = self.db.execute(
            "SELECT raw,mime,http_status,final_url,etag FROM pages WHERE canonical_url=?",
            (url,),
        ).fetchone()
        data = zlib.decompress(r["raw"])
        return Document(
            r["final_url"],
            data.decode() if r["mime"] != "application/pdf" else "",
            r["http_status"],
            r["mime"],
            r["etag"],
            data if r["mime"] == "application/pdf" else b"",
        )

    def renew(self, url):
        with self.db:
            self.db.execute(
                "UPDATE pages SET checked=?,changed=0 WHERE canonical_url=?",
                (time.time(), url),
            )

    def save(self, url, doc, page, stats, sha, sim, full_tokens, preview, prev):
        changed = prev is not None and prev["content_sha256"] != sha
        with self.db:
            if prev and (changed or prev["status"] != page.status):
                self.roll()
            self.db.execute(
                "INSERT OR REPLACE INTO pages VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    url,
                    doc.url,
                    zlib.compress(doc.binary or doc.text.encode(), 1),
                    doc.mime,
                    doc.status,
                    stats.get("title"),
                    stats.get("published"),
                    stats.get("updated"),
                    sim,
                    sha,
                    doc.etag,
                    int(page.status == "login_required"),
                    page.status,
                    dump(stats),
                    dump(page.warnings),
                    dump([x.metadata() for x in page.slices]),
                    page.mode,
                    full_tokens,
                    time.time(),
                    int(changed),
                    preview,
                ),
            )
            self.db.executemany(
                "INSERT INTO slices VALUES(?,?,?)",
                ((url, x.slice_id, dump(asdict(x))) for x in page.slices),
            )
            evicted = self.db.execute(
                "DELETE FROM pages WHERE canonical_url IN (SELECT canonical_url FROM pages ORDER BY checked DESC LIMIT -1 OFFSET 500)"
            )
            if evicted.rowcount:
                self.roll()

    def parsed(self, row):
        parts = self.db.execute(
            "SELECT body FROM slices WHERE url=? ORDER BY rowid", (row["url"],)
        ).fetchall()
        return Page(
            row["url"],
            row["status"],
            tuple(row["warnings"]),
            tuple(Slice(**json.loads(x[0])) for x in parts),
            row["mode"],
        )

    def one(self, url, slice_id):
        r = self.db.execute(
            "SELECT body FROM slices WHERE url=? AND slice_id=?", (url, slice_id)
        ).fetchone()
        if r:
            return Slice(**json.loads(r[0]))

    async def close(self):
        self.db.close()
        if self.redis is not None:
            await self.redis.aclose()
