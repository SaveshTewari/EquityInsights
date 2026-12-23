#!/usr/bin/env bash
# Equity Insights local installer — project-local venv only, no sudo, no system changes.
#
# Usage:
#   ./scripts/install.sh            Default: install floor ranges from requirements.txt
#   ./scripts/install.sh --locked   Install exact pins from requirements-lock.txt
#   ./scripts/install.sh --offline  Print offline/wheelhouse hint text and exit (see REPRODUCIBILITY.md)
set -euo pipefail
cd "$(dirname "$0")/.."

REQUIREMENTS_FILE="requirements.txt"
if [ "${1:-}" = "--locked" ]; then
  REQUIREMENTS_FILE="requirements-lock.txt"
elif [ "${1:-}" = "--offline" ]; then
  echo "Offline install hint: this script does not download anything for --offline."
  echo "On a networked machine with the same Python/platform, build a wheelhouse:"
  echo "  .venv/bin/python -m pip download -r requirements-lock.txt -d wheelhouse"
  echo "Then, offline (see REPRODUCIBILITY.md):"
  echo "  .venv/bin/python -m pip install --no-index --find-links wheelhouse -r requirements-lock.txt"
  echo "Or use: ./scripts/install.sh --locked  (exact pins, requires network/index access)"
  exit 0
fi

if [ ! -d .venv ]; then
  python3 -m venv .venv
fi
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r "$REQUIREMENTS_FILE"
.venv/bin/python -c "import fastapi, numpy, scipy, pydantic; print('Equity Insights dependencies OK')"
echo "Install complete. Start with: ./scripts/run.sh"
