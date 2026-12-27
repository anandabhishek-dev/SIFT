# Sift  ·  Hack the Flame 2.0

## Run on a Mac

Extract the repository archive into Downloads, or clone the repository. In Terminal, enter its Sift directory (adjust the path to your actual copy) and run

    cd ~/Downloads/HackTheFlame-Search/Sift
    bash run.sh

Open http://127.0.0.1:8000 and leave Terminal running. Stop with Control+C. If InspectKit already uses that port, use `PORT=8001 bash run.sh` and visit http://127.0.0.1:8001 instead.

First setup needs internet, Python 3 or uv, Node.js 22+ with npm, and a compiler with make. If the compiler is missing, run `xcode-select --install` on macOS and wait for installation to finish. The launcher uses uv to create a separate Python 3.12 environment and compiles the native library locally. The repository ships source rather than generated frontend assets; the first run builds the Next.js UI using `npm ci` and `npm run build`. After frontend changes use `make web` to rebuild.

## Try this demo

1. Keep Sample data selected. Search for Northwind Cloud. Switch between Engineering, Sales and Security and compare the top results. All sample pages are fictional.
2. Choose Engineering and open Northwind Cloud API rate limits. Ask “How many uploads per minute?” and press Inspect. Select Upload limits. Compare the slice and full JSON costs. The long reference includes a generated appendix.
3. Try checking “Each workspace can make 100 file uploads per minute.” It should fail because the source says “up to 100”. Copy the actual sentence to see it pass. Matching requires an exact sentence in normalized source text. It does not independently establish truth.
4. Return to the outline and open Limits by endpoint. Try the Python SDK page to see hidden-content warnings. Repeat a search to inspect the cache tier. Refresh requests revalidation.
5. For an agent-style demo, run `.venv/bin/python -m scripts.demo` from a second Terminal in the project directory. Match PORT if you changed it.

## Full setup

Stop the server, then use `bash run.sh --full` for FastEmbed, the BGE ONNX model and Playwright Chromium. The weights and Chromium download separately. Quick mode uses C BM25 when there are no model files. The health endpoint at /health reports active options. To enable JavaScript rendering, add specific trusted HTTPS hosts to INSPECT_JS_HOSTS in .env, separated by commas. Rendering runs only on demand for detected JavaScript shells.

For live search, copy `.env.example` to `.env` once and set TAVILY_API_KEY locally. Without a key, the engine tries DDGS. A live search can issue three provider queries plus page requests. Never put secrets in a search or commit .env. DDGS can rate-limit. Select Live web before entering a real query or use Inspect a URL for a public URL. Live failures never substitute fictional results.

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


## Benchmark runner

The included runner starts the local API on port 8787 by default and requires Node.js 22+. Prepare the backend without building the UI:

```bash
bash run.sh --setup
bash run-benchmark.sh --help
QUERY="Python official documentation" MODE=check bash run-benchmark.sh
```

Check mode performs a live search and page inspection; it can use Tavily credits if configured. The help command does not contact search providers or the benchmark service. Stop any server using the selected port before running. For a different port, set `PORT`; for an alternative foreground server, set `ENGINE_CMD`. Practice/final modes use the event service and require the organizer's authorization; follow the event instructions and keep resume handles and results private.

The benchmark adapter accepts `contract: "agent-search/1"` on the same three endpoints. The ordinary UI uses the separate local JSON schemas documented above. The presence of the adapter and offline tests is not a guarantee of a particular live benchmark score.
