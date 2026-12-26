#!/usr/bin/env bash
set -euo pipefail

if [ ! -x ".venv/bin/python" ]; then
  python3 -m venv .venv --system-site-packages
fi

./.venv/bin/python -m pip install --no-build-isolation --no-deps -e .
./.venv/bin/python -m alembic upgrade head
./.venv/bin/python scripts/seed_fixtures.py
echo "ULTRON environment setup complete."
