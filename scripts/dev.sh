#!/usr/bin/env bash
set -euo pipefail

PY_BIN="${PY_BIN:-python3}"
if [ -x ".venv/bin/python" ]; then
  PY_BIN=".venv/bin/python"
fi

echo "Starting ULTRON API on http://127.0.0.1:8000 (docs at /docs)..."
exec "$PY_BIN" -m uvicorn ultron_api.main:app --host 127.0.0.1 --port 8000 --reload
