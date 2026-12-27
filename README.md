# SIFT — Agent Search & Evidence Inspection

An agent-oriented search and web evidence engine developed for Hack the Flame 2.0. SIFT helps an agent find relevant sources, inspect their structure, and retrieve the portions needed to answer a query without loading every page into the model context.

## What it does

- Searches with Tavily or DuckDuckGo (DDGS) and ranks results using relevance, source signals, role and freshness.
- Inspects HTML and text PDFs, producing structured outlines and stable evidence slice IDs.
- Opens a selected section, table or accessible chart description, with source details and token estimates.
- Uses native C BM25 and fingerprints, optional BGE semantic ranking, and Redis/SQLite caching.
- Provides a Next.js interface, fictional sample mode, FastAPI endpoints and an event benchmark adapter.

## Architecture

```mermaid
flowchart LR
    A[Web UI or agent] --> B[FastAPI]
    B --> C[Search and ranking]
    C --> D[Tavily / DDGS]
    B --> E[Page inspection and evidence slices]
    C --> F[Native C / optional BGE]
    E --> G[HTML / PDF parsing]
    C --> H[Redis / SQLite cache]
    E --> H
```

## Quick start (macOS / Linux)

Requirements: Python 3 or uv, Node.js 22+ with npm, a C compiler and make. Initial installation needs internet. On macOS, install Command Line Tools with `xcode-select --install` if required.

From the repository root:

```bash
cd Sift
cp .env.example .env
bash run.sh
```

Only copy the template on a fresh setup; do not overwrite an existing local configuration. Open **http://127.0.0.1:8000**. Try Sample data first; it uses fictional pages and requires no search API key. For live web search, set your own optional `TAVILY_API_KEY` inside the private `.env` file.

The launcher creates an isolated Python environment, compiles native C code and builds the frontend. Use `PORT=8001 bash run.sh` if port 8000 is busy. Stop the server with Ctrl+C.

## API

| Endpoint | Purpose |
| --- | --- |
| `GET /health` | Active runtime options |
| `GET /docs` | Interactive API schemas |
| `POST /find` | Search and rank sources |
| `POST /inspect` | Inspect a URL and discover evidence slices |
| `POST /open` | Retrieve a selected slice |

## Development and validation

Run these commands from the `Sift/` directory:

```bash
bash run.sh --test
make sanitize
```

For backend-only setup (without a frontend build), use `bash run.sh --setup`. For the optional semantic model and browser rendering, use `bash run.sh --full`. The included benchmark runner has a `--help` option; its live check and event runs are separate from the offline test suite.

See [the detailed SIFT guide](Sift/README.md) for configuration, demo examples, the benchmark runner and known limitations.

## Publication and security

This source snapshot is intended for local development and demonstrations. Search queries can be transmitted to configured providers, and public and authorized page content may be cached locally. Do not publish the unauthenticated backend as an internet-facing service. Never commit API keys, environment files, local databases, private benchmark handles or logs. See [SECURITY.md](SECURITY.md).

Search ranking and content warnings are heuristic; a returned source or matching quotation does not independently establish truth. No live benchmark score is claimed in this repository.

Third-party notices supplied with the frontend are retained in `Sift/frontend/licenses/`. A repository-wide license has not been selected in this source snapshot.
