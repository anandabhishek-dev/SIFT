#!/bin/bash
set -eu
cd "$(dirname "$0")"
root="$(cd .. && pwd)"
if ! curl -fsS --max-time 10 http://127.0.0.1:8000/health >/dev/null; then
    echo "Start Sift with bash run.sh in its own Terminal first."
    exit 1
fi
if [ ! -x .venv/bin/python ]; then
    "$root/.venv/bin/python" -m venv .venv
fi
.venv/bin/python -m pip install -q "mcp==1.30.0"
.venv/bin/python check.py
