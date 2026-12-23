#!/usr/bin/env bash
# Equity Insights launcher — binds localhost only, fully offline after install.
set -euo pipefail
cd "$(dirname "$0")/.."
PORT="${EQUITY_INSIGHTS_PORT:-8000}"
echo "Equity Insights starting at http://127.0.0.1:${PORT}  (Ctrl+C to stop)"
exec .venv/bin/python -m uvicorn equity_insights.app.main:app --host 127.0.0.1 --port "${PORT}"
