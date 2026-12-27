# Deploy SIFT

This overlay keeps local and benchmark workflows unchanged. The root Dockerfile builds the Next.js static UI, Python dependencies, and Linux native C library, then runs a single FastAPI worker on the host's PORT.

## Railway

1. Apply the overlay in the repository root (contains Sift/), commit and push the changes.
2. In Railway, create a new project from the GitHub repository. Keep service root at repository root, not Sift/. Railway detects the root Dockerfile; railway.json sets a health check.
3. Default public mode requires no API keys. Keep SIFT_HOSTED_MODE=sample (or leave it unset); don't add TAVILY_API_KEY for the public demo.
4. After a successful deployment, generate a domain under service Settings > Networking. Check /health, then open the root page and search the Northwind Cloud sample. Inspect and open a slice.
5. Check the deployment logs if the build or startup fails.

Render alternative: create a Docker Web Service from the same repository, root directory empty, Dockerfile path ./Dockerfile, health check /health. The default demo can use a free instance if build/runtime resources are sufficient.

## Modes

* Public sample (default): only bundled fictional sample data. Live search, arbitrary URLs and benchmark account requests are blocked on the server; the live-web control is disabled.
* Private live: set SIFT_HOSTED_MODE=private and SIFT_DEMO_PASSWORD to a long randomly-generated ASCII password (at least 16 characters) in the host's variables. Optional TAVILY_API_KEY enables live search. Browser requests require HTTP Basic authentication (user: sift). Use HTTPS only and share credentials with trusted teammates, not publicly. Live requests are capped at 30 per UTC day by default (SIFT_LIVE_REQUESTS_DAY); each may use multiple provider calls. Limits are per process, reset on restart, and are not hard spend caps. Set provider spending limits as well. Keep the replica count at one. No authenticated-site benchmark requests, browser rendering, or BGE model in hosted mode by default.

The local SQLite cache is intentionally ephemeral (under /tmp), and may disappear on restart. Don't store confidential material or add a public database endpoint. The hosted guard bounds body size, request rate and execution concurrency, but private live mode is not a fully isolated production multi-user service. Do not distribute the password widely.

## Validation

From Sift/: `python -m unittest discover -s tests -p test_hosting_guard.py`. Tests use an in-process mock ASGI service, not a search provider.

The container build must be validated on the chosen host; these files were reviewed and the guard tested locally without Docker. If deployment reports an error, check the Build Logs and Deploy Logs.
