# Sift  ·  Hack the Flame 2.0

## Team setup

Start in the repository's Sift directory. Install Node.js 22 LTS with npm, Python 3 or uv, make and a C compiler. On Mac use `xcode-select --install` if needed. The first run builds the frontend and needs internet.

    cd Sift
    bash run.sh

Keep this terminal running. Open http://127.0.0.1:8000 and try Sample data. For changes to the frontend run `make web` again. Use `bash run.sh --full` for optional semantic search and Chromium. Each teammate creates their own local .env. See [MCP setup](agent_bridge/README.md) for the agent demo.

For a controlled timing test from Sift run `.venv/bin/python scripts/speed_bench.py`. It uses synthetic pages and delays. Use fresh live queries separately to measure network performance.

## Try this demo

1. Keep Sample data selected. Search for Northwind Cloud. Switch between Engineering, Sales and Security and compare the top results. All sample pages are fictional.
2. Choose Engineering and open Northwind Cloud API rate limits. Ask “How many uploads per minute?” and press Inspect. Select Upload limits. Compare the slice and full JSON costs. The long reference includes a generated appendix.
3. Try checking “Each workspace can make 100 file uploads per minute.” It should fail because the source says “up to 100”. Copy the actual sentence to see it pass. Matching requires an exact sentence in normalized source text. It does not independently establish truth.
4. Return to the outline and open Limits by endpoint. Try the Python SDK page to see hidden-content warnings. Repeat a search to inspect the cache tier. Refresh requests revalidation.
5. For an agent-style demo, run `.venv/bin/python -m scripts.demo` from a second Terminal in the project directory. Match PORT if you changed it.

## Full setup

Stop the server, then use `bash run.sh --full` for FastEmbed, the BGE ONNX model and Playwright Chromium. The weights and Chromium download separately. Quick mode uses C BM25 when there are no model files. The health endpoint at /health reports active options. To enable JavaScript rendering, add specific trusted HTTPS hosts to INSPECT_JS_HOSTS in .env, separated by commas. Rendering runs only on demand for detected JavaScript shells.

For live search, copy .env.example to .env once and set TAVILY_API_KEY locally. Without a key, the engine tries DDGS. A live search can issue three provider queries plus page requests. Never put secrets in a search or commit .env. DDGS can rate-limit. Select Live web before entering a real query or use Inspect a URL for a public URL. Live failures never substitute fictional results.

Redis is optional. Start a local Redis server for L1 or set REDIS_URL. SQLite at data/db.sqlite3 is the fallback and stores raw pages, derived slices and search results. Use this as a local demo. Do not expose the unauthenticated API to the public internet. Treat all web content as untrusted. The filters are heuristic. For production, isolate outbound requests, rendering and PDF parsing and add authentication, quotas and resource limits.

## HTTP interface

See /docs for schemas. Send JSON with POST. The API defaults to live searches. These are sample requests.

    /find     {"query":"Northwind Cloud","role":"engineering","freshness":"any","mode":"sample"}
    /inspect  {"url":"https://docs.northwind.invalid/api/rate-limits","query":"How many uploads per minute?"}
    /open     {"url":"https://docs.northwind.invalid/api/rate-limits","slice_id":"REPLACE_WITH_RECOMMENDED_ID"}

Use a returned slice_id for the same URL. /open accepts an optional claim. A stale or unknown slice ID returns HTTP 409. Call /inspect again. Set refresh to true in /inspect or /find to recheck sources. Strict date windows exclude undated results. The any window permits unknown dates. Scores are heuristics. Version comparisons depend on comparable sources being found. Outlines are capped at 16 entries and depend on the query. Charts use accessible labels and descriptions. Text PDFs support simple two-column layouts and ruled tables. Scans need OCR.

## Verification

- `bash run.sh --test` runs the offline suite. Two optional integration tests skip by default.
- After full setup, run `SIFT_TEST_REAL=1 bash run.sh --test` for actual ONNX and Chromium.
- `make sanitize` checks native code with AddressSanitizer and UBSan.
- `.venv/bin/python -m scripts.cache_bench` measures the sample search service with a running Redis server and temporary SQLite. It excludes HTTP client overhead.
- Token counts use cl100k_base if cached, otherwise labeled estimates. To prime the encoding again run `.venv/bin/python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')"` and restart. The UI compares the displayed JSON responses to the selected page's readable text. It excludes prior interactions and request prompts.

Local tests are independent of the official event benchmark. Live Tavily and DDGS results require verification with your own network.
