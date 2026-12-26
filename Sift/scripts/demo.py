"""Talk to the running HTTP server as a minimal agent. No external services."""

import os

import httpx

from backend.engine.tokens import count, method


def run():
    with httpx.Client(
        base_url="http://127.0.0.1:" + os.getenv("PORT", "8000"),
        trust_env=False,
        timeout=30,
    ) as client:
        total = 0

        def call(path, **data):
            nonlocal total
            r = client.post(path, json=data)
            r.raise_for_status()
            total += count(r.text)
            payload = r.json()
            print(path, payload["trace"]["tier"], payload["trace"]["elapsed_ms"], "ms")
            return payload

        found = call(
            "/find",
            query="Northwind Cloud",
            role="engineering",
            freshness="any",
            mode="sample",
        )
        url = found["results"][0]["url"]
        outline = call("/inspect", url=url, query="How many uploads per minute?")
        opened = call("/open", url=url, slice_id=outline["recommended_slice_id"])
        assert (
            opened["text"]
            == "Each workspace can make up to 100 file uploads per minute."
        )
        print(opened["text"])
        if method() == opened["token_method"]:
            savings = 100 * (1 - total / opened["full_tokens"])
            print(
                f"{method()} · {total} tokens in three JSON responses vs {opened['full_tokens']} full-page text tokens · {savings:.2f}% saved"
            )
            assert savings >= 70


if __name__ == "__main__":
    run()
