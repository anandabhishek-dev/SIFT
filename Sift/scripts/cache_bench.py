"""Measure independent Redis and SQLite query hits against local fixtures."""

import asyncio
import os
import statistics
import time

from redis.asyncio import Redis

from backend.engine.cache import Store
from backend.engine.pages import Pages
from backend.search.semantic import Semantic
from backend.search.service import Search


async def main():
    client = Redis.from_url(
        os.getenv("REDIS_URL", "redis://localhost:6379/0"), socket_connect_timeout=1
    )
    try:
        await client.ping()
    except Exception:
        print("No Redis connection. Set REDIS_URL or start Redis and retry.")
        return
    store = Store(
        ":memory:" if os.getenv("SIFT_BENCH_MEMORY") else os.environ["SIFT_BENCH_DB"],
        client,
    )
    search = Search(Pages(store), Semantic(False))

    async def measure(layer):
        start = time.perf_counter()
        data = await search.find("Northwind Cloud", "engineering", "any", mode="sample")
        assert data["trace"]["tier"] == layer
        return (time.perf_counter() - start) * 1000

    cold = await measure("Sample")
    warm = [await measure("L1") for _ in range(50)]
    store.redis = None
    disk = [await measure("L2") for _ in range(50)]
    print(f"Local sample cold, 1 run: {cold:.3f} ms")
    for label, values in [("L1 Redis", warm), ("L2 SQLite", disk)]:
        print(
            f"{label}, 50 runs: p50 {statistics.median(values):.3f} ms, p95 {sorted(values)[47]:.3f} ms"
        )
        assert statistics.median(values) < cold
    store.redis = client
    await store.close()


if __name__ == "__main__":
    import tempfile

    from dotenv import load_dotenv

    load_dotenv()
    with tempfile.TemporaryDirectory() as d:
        os.environ["SIFT_BENCH_DB"] = d + "/db.sqlite3"
        asyncio.run(main())
