# Build the static Next.js playground separately from the Python runtime.
FROM node:22-bookworm-slim AS web
WORKDIR /build
ENV NEXT_TELEMETRY_DISABLED=1
COPY Sift/frontend/package.json Sift/frontend/package-lock.json ./
RUN npm ci
COPY Sift/frontend/ ./
RUN npm run build

FROM python:3.12-slim-bookworm AS build
RUN apt-get update && apt-get install -y --no-install-recommends build-essential && rm -rf /var/lib/apt/lists/*
WORKDIR /build
COPY Sift/requirements.txt ./
RUN python -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir -r requirements.txt
COPY Sift/Makefile ./
COPY Sift/native/ native/
RUN make

FROM python:3.12-slim-bookworm
ENV PATH="/opt/venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    SIFT_HOSTED_MODE=sample SIFT_DB=/tmp/sift-cache.sqlite3 SIFT_EMBED=0 \
    REDIS_URL="" INSPECT_JS_HOSTS=""
RUN useradd --create-home --uid 10001 sift
WORKDIR /app/Sift
COPY --from=build /opt/venv /opt/venv
COPY Sift/backend/ backend/
COPY --from=build /build/native/libsearchcore.so native/libsearchcore.so
COPY --from=web /build/out frontend/out/
USER sift
EXPOSE 8080
CMD ["sh", "-c", "exec python -m uvicorn backend.hosted:app --host 0.0.0.0 --port \"${PORT:-8080}\" --workers 1 --limit-concurrency 32 --no-access-log"]
