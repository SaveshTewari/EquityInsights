#!/usr/bin/env bash
# EquityLens release verification — run before tagging/releasing.
#
# Steps (each prints a PASS/FAIL line; the script fails fast):
#   (a) Python version check (>= 3.11 per pyproject.toml)
#   (b) Import smoke: equitylens + subpackages
#   (c) Full test suite: .venv/bin/python -m pytest tests/ -q
#       Skipped when SKIP_TESTS=1 (smoke runs / CI already ran the suite)
#   (d) compileall check over equitylens/, scripts/, tests/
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

PY="${EQUITYLENS_PYTHON:-.venv/bin/python}"
FAILURES=0

pass() { echo "PASS: $*"; }
fail() { echo "FAIL: $*"; FAILURES=$((FAILURES + 1)); }

echo "== EquityLens release verification =="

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
if "$PY" - <<'PYEOF'
import equitylens
import equitylens.app.main
import equitylens.core
import equitylens.dataio
import equitylens.evidence
import equitylens.regulatory
import equitylens.security
import equitylens.stats
import equitylens.succession
print(f"equitylens {equitylens.__version__}")
PYEOF
then
  pass "equitylens + subpackages import"
else
  fail "equitylens import smoke"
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
if "$PY" -m compileall -q equitylens scripts tests; then
  pass "compileall equitylens scripts tests"
else
  fail "compileall equitylens scripts tests"
fi

# --- (e) External URLs in templates/static ------------------------------
echo "-- (e) External URL check (templates/static) --"
URL_HITS="$(grep -R "http://\|https://" equitylens/app/templates equitylens/app/static 2>/dev/null | grep -v "127.0.0.1" || true)"
if [ -z "$URL_HITS" ]; then
  pass "no external URLs in equitylens/app/templates or equitylens/app/static"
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
