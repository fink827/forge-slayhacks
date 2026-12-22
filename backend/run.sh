#!/usr/bin/env bash
# Start the FORGE CAD/AI backend. Loads backend/.env (e.g. ANTHROPIC_API_KEY) if present.
set -euo pipefail
cd "$(dirname "$0")"
if [ -f .env ]; then set -a; . ./.env; set +a; fi
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt
fi
exec .venv/bin/python -m uvicorn forge.api:app --host "${FORGE_HOST:-127.0.0.1}" --port "${PORT:-8000}"
