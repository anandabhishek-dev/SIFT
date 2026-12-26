"""Sift public contract. Local FastAPI and exported Next.js share one origin."""

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff

from backend.engine.cache import Store
from backend.engine.pages import Pages
from backend.engine.reader import Reader
from backend.engine.tokens import count, method
from backend.inspector.fetch import Refused, download
from backend.search.models import FreshnessFilter, FreshnessStatus
from backend.search.semantic import Semantic
from backend.search.service import Search

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
Query = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)
]
URL = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=8, max_length=2048)
]
Role = Literal["engineering", "security", "sales"]
Mode = Literal["live", "sample"]


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Find(Schema):
    query: Query
    role: Role = "engineering"
    freshness: FreshnessFilter = "any"
    mode: Mode = "live"
    refresh: bool = False


class Inspect(Schema):
    url: URL
    query: Query
    refresh: bool = False


class Open(Schema):
    url: URL
    slice_id: str = Field(pattern=r"^[a-f0-9]{18}$")
    claim: str | None = Field(default=None, min_length=1, max_length=2400)


class Step(Schema):
    label: str
    ms: float


class Trace(Schema):
    tier: Literal["L1", "L2", "L3", "Sample"]
    elapsed_ms: float
    steps: list[Step]
    page_reads: dict[str, int] = Field(default_factory=dict)


class Result(Schema):
    url: str
    title: str
    published_or_updated_date: str | None
    date_source: str | None
    trust_score: float | None = Field(ge=0, le=1)
    relevance_score: float = Field(ge=0, le=1)
    reason: str
    freshness_status: FreshnessStatus
    provider: str
    warnings: list[str]
    simhash_64: str
    similar_pages: int


class Found(Schema):
    query: str
    role: Role
    freshness: FreshnessFilter
    mode: Mode
    provider_used: str | None
    fallback_used: bool
    ranker: str
    candidates: int
    usable: int
    filtered: dict[str, int]
    failed_queries: int
    results: list[Result]
    trace: Trace


Kind = Literal["section", "table", "chart"]


class Entry(Schema):
    heading: str
    slice_id: str
    parent_id: str | None
    kind: Kind
    estimated_tokens: int


class Source(Schema):
    url: str
    source_url: str
    full_tokens: int
    token_method: str
    content_sha256: str
    trace: Trace


class Inspected(Source):
    status: str
    mode: str
    changed: bool
    warnings: list[str]
    recommended_slice_id: str | None
    outline: list[Entry]


class Table(Schema):
    headers: list[list[str]]
    rows: list[list[str]]


class Chart(Schema):
    caption: str
    accessible_text: str
    labels: list[str]


class Opened(Source):
    slice_id: str
    kind: Kind
    heading: str
    text: str
    data: Table | Chart | None
    quotes: list[str]
    claim_supported: bool | None
    date: str | None = None
    warnings: list[str] = Field(default_factory=list)
    slice_tokens: int
    slice_savings_percent: float


class Metered(APIRoute):
    """Measure the actual serialized JSON including metadata and trace."""

    def get_route_handler(self):
        handle = super().get_route_handler()

        async def measured(request):
            response = await handle(request)
            response.headers["X-Sift-Tokens"] = str(count(response.body.decode()))
            response.headers["X-Sift-Tokenizer"] = method()
            return response

        return measured


def create_app(*, store=None, loader=download, provider=None, semantic=None):
    @asynccontextmanager
    async def life(app):
        redis_url = os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0")
        cache = store
        if cache is None:
            try:
                hot = (
                    Redis.from_url(
                        redis_url,
                        socket_timeout=0.12,
                        socket_connect_timeout=0.12,
                        retry=Retry(NoBackoff(), 0),
                    )
                    if redis_url
                    else None
                )
            except ValueError:
                hot = None
            cache = Store(os.getenv("SIFT_DB", ROOT / "data/db.sqlite3"), hot)
        embed = (
            semantic
            if semantic is not None
            else Semantic(enabled=os.getenv("SIFT_EMBED", "1") != "0")
        )
        method()
        app.state.pages = Pages(cache, loader)
        app.state.search = Search(app.state.pages, embed, provider)
        app.state.reader = Reader(app.state.pages, embed)
        yield
        if store is None:
            await cache.close()

    app = FastAPI(lifespan=life, title="Sift · Agent Search", version="1.0")
    app.router.route_class = Metered

    @app.exception_handler(Refused)
    async def refusal(req: Request, exc: Refused):
        code = str(exc)
        status = (
            409
            if code == "slice_missing_or_changed"
            else (503 if code == "providers_unavailable" else 422)
        )
        return JSONResponse({"detail": code}, status_code=status)

    @app.post("/find", response_model=Found)
    async def find(req: Find):
        return await app.state.search.find(**req.model_dump())

    @app.post("/inspect", response_model=Inspected)
    async def inspect(req: Inspect):
        return await app.state.reader.inspect(**req.model_dump())

    @app.post("/open", response_model=Opened)
    async def open_slice(req: Open):
        return await app.state.reader.open(**req.model_dump())

    @app.get("/health")
    async def health():
        engine = app.state.search
        return {
            "status": "ok",
            "native": True,
            "bge": bool(getattr(engine.semantic, "model", None)),
            "tokens": method(),
            "tavily": bool(os.getenv("TAVILY_API_KEY")),
            "redis": bool(await engine.store.hot("health", "exists") is not None),
        }

    if (ROOT / "frontend/out/index.html").is_file():
        app.mount(
            "/",
            StaticFiles(directory=ROOT / "frontend/out", html=True),
            name="playground",
        )
    from backend.benchmark import install_benchmark
    install_benchmark(app)
    return app


app = create_app()
