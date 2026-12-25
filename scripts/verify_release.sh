#!/usr/bin/env bash
# Equity Insights release verification — run before tagging/releasing.
#
# Steps (each prints a PASS/FAIL line; the script fails fast):
#   (a) Python version check (>= 3.11 per pyproject.toml)
#   (b) Import smoke: equity_insights + subpackages
#   (c) Full test suite: .venv/bin/python -m pytest tests/ -q
#       Skipped when SKIP_TESTS=1 (smoke runs / CI already ran the suite)
#   (d) compileall check over equity_insights/, scripts/, tests/
#   (e) No external URLs in app templates/static (offline-first guarantee;
#       loopback URLs such as 127.0.0.1 are ignored)
#   (f) git status --porcelain warning (working-tree dirt is a warning,
#       not a failure)
#
# Usage:
#   ./scripts/verify_release.sh
#   SKIP_TESTS=1 ./scripts/verify_release.sh
set -euo pipefail
cd "$(dirname "$0")/.."

PY="${EQUITY_INSIGHTS_PYTHON:-.venv/bin/python}"
FAILURES=0

VERIFY_TMPDIR="$(mktemp -d -t equity-insights-verify.XXXXXX)"
cleanup_verify_tmp() {
  if [ -n "${VERIFY_TMPDIR:-}" ] && [ -d "$VERIFY_TMPDIR" ]; then
    rm -rf "$VERIFY_TMPDIR"
  fi
}
trap cleanup_verify_tmp EXIT
trap 'cleanup_verify_tmp; exit 130' INT
trap 'cleanup_verify_tmp; exit 143' TERM

# Always isolate verification from any persistent or caller-supplied database.
VERIFY_DB="$VERIFY_TMPDIR/verify_release.db"
if [ -n "${EQUITY_INSIGHTS_DB:-}" ]; then
  echo "INFO: overriding caller EQUITY_INSIGHTS_DB with isolated temporary database"
fi
export EQUITY_INSIGHTS_DB="$VERIFY_DB"

pass() { echo "PASS: $*"; }
fail() { echo "FAIL: $*"; FAILURES=$((FAILURES + 1)); }

echo "== Equity Insights release verification =="

# --- (a) Python version -------------------------------------------------
echo "-- (a) Python version --"
if [ "$PY" = ".venv/bin/python" ] && [ ! -x "$PY" ]; then
  PY="python3"
  echo "WARN: .venv/bin/python not found/executable, falling back to python3"
fi
if "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'; then
  pass "Python >= 3.11 ($("$PY" --version 2>&1))"
else
  fail "Python >= 3.11 required, found: $("$PY" --version 2>&1 || echo unknown)"
fi

# --- (b) Import smoke ---------------------------------------------------
echo "-- (b) Import smoke --"
if EQUITY_INSIGHTS_DB="$VERIFY_DB" "$PY" - <<'PYEOF'
import os
from pathlib import Path
import equity_insights
import equity_insights.app.db as db_module

expected = Path(os.environ["EQUITY_INSIGHTS_DB"]).resolve()
if expected == db_module.DEFAULT_DB_PATH.resolve():
    raise RuntimeError("Refusing to run import smoke against persistent default database")

import equity_insights.app.main
if db_module.get_db_path().resolve() != expected:
    raise RuntimeError(f"App DB path escaped isolation: {db_module.get_db_path()}")

import equity_insights.core
import equity_insights.dataio
import equity_insights.evidence
import equity_insights.regulatory
import equity_insights.security
import equity_insights.stats
import equity_insights.succession
print(f"equity_insights {equity_insights.__version__} (isolated DB verified)")
PYEOF
then
  pass "equity_insights + subpackages import"
else
  fail "equity_insights import smoke"
fi

# --- (c) Full test suite ------------------------------------------------
echo "-- (c) Test suite --"
if [ "${SKIP_TESTS:-0}" = "1" ]; then
  echo "SKIP: SKIP_TESTS=1 set, skipping full test suite"
else
  if "$PY" -m pytest tests/ -q; then
    pass "pytest tests/ -q"
  else
    fail "pytest tests/ -q (see output above)"
  fi
fi

# --- (d) compileall -----------------------------------------------------
echo "-- (d) compileall --"
if "$PY" -m compileall -q equity_insights scripts tests; then
  pass "compileall equity_insights scripts tests"
else
  fail "compileall equity_insights scripts tests"
fi

# --- (e) External URLs in templates/static ------------------------------
echo "-- (e) External URL check (templates/static) --"
URL_HITS="$(grep -R "http://\|https://" equity_insights/app/templates equity_insights/app/static 2>/dev/null | grep -v "127.0.0.1" || true)"
if [ -z "$URL_HITS" ]; then
  pass "no external URLs in equity_insights/app/templates or equity_insights/app/static"
else
  fail "external URLs found in templates/static:"
  echo "$URL_HITS"
fi

# --- (f) Working-tree status (warning only) -----------------------------
echo "-- (f) git status --"
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  if [ -n "$(git status --porcelain)" ]; then
    echo "WARN: working tree is not clean (git status --porcelain):"
    git status --porcelain
  else
    pass "working tree clean"
  fi
else
  echo "WARN: not a git working tree, skipping git status check"
fi

echo "== Summary =="
if [ "$FAILURES" -ne 0 ]; then
  echo "FAIL: release verification failed with $FAILURES failing check(s)"
  exit 1
fi
echo "PASS: all release verification checks passed"
