#!/usr/bin/env bash
# EquityLens launcher — binds localhost only, fully offline after install.
set -euo pipefail
cd "$(dirname "$0")/.."
PORT="${EQUITYLENS_PORT:-8000}"
echo "EquityLens starting at http://127.0.0.1:${PORT}  (Ctrl+C to stop)"
exec .venv/bin/python -m uvicorn equitylens.app.main:app --host 127.0.0.1 --port "${PORT}"
