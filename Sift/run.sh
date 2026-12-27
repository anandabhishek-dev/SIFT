#!/usr/bin/env bash
# Isolated setup for macOS and Linux. Never changes the system Python.
set -eu
if [ "$#" -eq 0 ];then set -- --quick;fi
if [ "$#" -ne 1 ]; then
  echo "Usage: bash run.sh [--quick|--full|--test|--setup]" >&2
  exit 2
fi
case "$1" in
  --quick|--full|--test|--setup) ;;
  -h|--help) echo "Usage: bash run.sh [--quick|--full|--test|--setup]"; exit 0 ;;
  *) echo "Unknown option: $1" >&2; exit 2 ;;
esac
cd "$(dirname "$0")"
if ! command -v cc >/dev/null || ! command -v make >/dev/null || { [ "$(uname)" = Darwin ] && ! xcode-select -p >/dev/null 2>&1; }; then
  echo "A C compiler and make are required. On Mac, run xcode-select --install, wait for it to finish and rerun this script."
  exit 1
fi
make
if command -v uv >/dev/null; then
  UV=uv
else
  if [ ! -x .bootstrap/bin/uv ];then
    python3 -m venv .bootstrap
    .bootstrap/bin/python -m pip install "uv>=0.6"
  fi
  UV=.bootstrap/bin/uv
fi
if [ ! -x .venv/bin/python ]; then
  "$UV" venv --python 3.12 .venv
fi
PY=.venv/bin/python
"$PY" -c 'import sys;assert sys.version_info>=(3,10),"Use Python 3.10 or later in a fresh Sift directory"'
if [ ! -f .venv/base-ready ] || [ requirements.txt -nt .venv/base-ready ];then
  "$UV" pip install --python "$PY" -r requirements.txt
  "$PY" -c "import tiktoken; tiktoken.get_encoding('cl100k_base')" || echo "Using labeled character estimates. See README for token setup."
  touch .venv/base-ready
fi
if [ "$1" = "--setup" ]; then
  echo "Backend dependencies and native library are ready. Activate .venv or launch the benchmark runner."
  exit 0
fi
if [ "$1" = "--full" ] 2>/dev/null; then
  "$UV" pip install --python "$PY" -r requirements-extra.txt
  if [ ! -s .model/model_optimized.onnx ]; then
    "$PY" scripts/model.py || echo "Model unavailable. Continuing with C BM25."
  fi
  "$PY" -m playwright install chromium || echo "Renderer unavailable. HTTP still works."
fi
if [ "$1" = "--test" ] 2>/dev/null; then
  "$UV" pip install --python "$PY" -r requirements-test.txt
  exec "$PY" -m pytest -q -s tests
fi
if [ ! -f frontend/out/index.html ];then
  if ! command -v node >/dev/null || ! command -v npm >/dev/null || ! node -e 'process.exit(Number(process.versions.node.split(".")[0]) < 22 ? 1 : 0)'; then
    echo "Node.js 22+ and npm are required to build the frontend." >&2
    exit 1
  fi
  NEXT_TELEMETRY_DISABLED=1 make web
fi
port=$(printenv PORT || printf '8000')
echo "Keep this terminal open. After startup, open http://127.0.0.1:$port"
exec "$PY" -m uvicorn backend.api:app --host 127.0.0.1 --port "$port" --no-access-log
