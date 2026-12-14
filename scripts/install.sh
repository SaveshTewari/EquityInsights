#!/usr/bin/env bash
# EquityLens local installer — project-local venv only, no sudo, no system changes.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -d .venv ]; then
  python3 -m venv .venv
fi
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
.venv/bin/python -c "import fastapi, numpy, scipy, pydantic; print('EquityLens dependencies OK')"
echo "Install complete. Start with: ./scripts/run.sh"
