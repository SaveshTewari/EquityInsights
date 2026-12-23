# REPRODUCIBILITY.md — Equity Insights environment & release reproducibility

How to recreate the tested Equity Insights environment, verify a release, and
restore the project years later. Companion files:
[`requirements-lock.txt`](requirements-lock.txt) (exact pins),
[`scripts/diagnose.py`](scripts/diagnose.py) (environment snapshot),
[`scripts/verify_release.sh`](scripts/verify_release.sh) (release gate),
[`scripts/install.sh`](scripts/install.sh) (installer, incl. `--locked`).

## Supported Python versions

| Policy | Versions |
|---|---|
| Declared requirement (`pyproject.toml`) | `>=3.11` (`requires-python`) |
| Supported / tested policy range | **3.11 – 3.13** |
| Version this lockfile was generated & tested on | **3.12.3** (Ubuntu 24.04, Linux x86_64, glibc 2.39) — 2026-12-14 |

Notes:

- Python < 3.11 is unsupported; `scripts/diagnose.py` and
  `scripts/verify_release.sh` both check for `>=3.11`.
- Python > 3.13 is outside the tested policy range: it may work, but it is
  not a version the lockfile was generated on. Wheels for some pinned
  packages (notably `numpy`, `scipy`, `pydantic_core`, `uvloop`) are
  CPython-version- and platform-specific — on an untested
  interpreter/platform pip may have to build from source or fail to
  resolve. If that happens, use Python 3.12 (or another 3.11–3.13) on
  Linux x86_64, the platform the pins were frozen on.
- Always create the virtualenv with the interpreter you intend to run:
  this project is venv-local only (`.venv/`), never system-installed.

## Clean install from the lockfile

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-lock.txt
.venv/bin/python -c "import equity_insights; print(equity_insights.__version__)"
./scripts/run.sh   # http://127.0.0.1:8000
```

Equivalent via the installer (`--locked` uses the exact pins instead of
the floor ranges in `requirements.txt`; default behaviour is unchanged):

```bash
./scripts/install.sh --locked
./scripts/install.sh          # default: requirements.txt (floor ranges)
```

The lockfile pins the full runtime + test dependency closure as installed
on 2026-12-14 (fastapi, starlette, uvicorn, pydantic/pydantic-core,
numpy, scipy, Jinja2/MarkupSafe, python-multipart, anyio, … plus pytest
and httpx for tests). `pypdf` is an optional *regulatory extra*
(`pyproject.toml` `[project.optional-dependencies]`); it is recorded
commented-out in `requirements-lock.txt` and is **not** installed by the
lockfile. Add it explicitly only if you need PDF extraction:

```bash
.venv/bin/pip install "pypdf>=4.0"
```

## Offline / air-gapped install (wheelhouse procedure)

Documented procedure — deliberately **not** executed here; do this on a
machine with network access, then carry the wheelhouse across by trusted
media:

```bash
# On a networked machine with the SAME Python version/platform as target:
mkdir wheelhouse
python3 -m venv .venv
.venv/bin/pip download -r requirements-lock.txt -d wheelhouse

# Transfer the project directory + wheelhouse/ to the offline machine, then:
.venv/bin/pip install --no-index --find-links wheelhouse -r requirements-lock.txt
```

Cautions:

- Wheels are tied to Python version + platform (e.g. `cp312`, `linux_x86_64`
  / manylinux, glibc). Download with the target interpreter, or with
  `pip download --python-version 3.12 --platform manylinux_2_39_x86_64
  --only-binary=:all:` if you must cross-download — and expect to verify.
- A wheelhouse built for 3.12.3/Linux x86_64 will not install on, say,
  macOS or Python 3.13. Rebuild it per target platform.
- After an offline install, run `scripts/diagnose.py` and
  `SKIP_TESTS=1 scripts/verify_release.sh` (see below) to sanity-check.

## Environment diagnostics

```bash
.venv/bin/python scripts/diagnose.py          # human-readable
.venv/bin/python scripts/diagnose.py --json   # machine-readable
```

Stdlib-only, never raises, always exits 0. Reports: Python version and
supported-range check (`>=3.11`), platform, importability + versions of
fastapi/numpy/scipy/pydantic/uvicorn/Jinja2, `equity_insights.__version__`,
database path + `schema_version` (`PRAGMA user_version`) + integrity
(opened read-only; a missing DB is reported, never created), regulatory
packages present + `active_package_id`, disk space for the data
directory, approximate memory, and short git HEAD. Attach this output
(not secrets — none are read; the absolute DB path is your own machine's
path) to bug reports.

## Release verification

```bash
./scripts/verify_release.sh            # python check, import smoke,
                                       # FULL test suite, compileall,
                                       # external-URL check, git status
SKIP_TESTS=1 ./scripts/verify_release.sh   # same, without the test suite
```

Each step prints a `PASS`/`FAIL` line; any failure exits non-zero.
The git-status step is a warning only (dirty tree ⇒ warn, don't fail).
The external-URL step fails if any `http(s)://` URL other than loopback
(`127.0.0.1`) appears under `equity_insights/app/templates/` or
`equity_insights/app/static/` — Equity Insights is offline-first after install.

## Version verification

Three places carry the release version and **must match exactly** at
release time (the release owner enforces this; it is not automated here):

1. `equity_insights/__init__.py` — `__version__`
2. `pyproject.toml` — `[project] version`
3. `equity_insights/app/main.py` — `VERSION` (the API/`FastAPI(version=…)` value)

Check before release:

```bash
grep -n "__version__" equity_insights/__init__.py
grep -n "^version" pyproject.toml
grep -n "^VERSION" equity_insights/app/main.py
.venv/bin/python scripts/diagnose.py   # prints equity_insights.__version__
```

## Dependency upgrade procedure

1. Bump the floor in `pyproject.toml` (and mirror it in `requirements.txt`),
   e.g. `numpy>=X.Y`.
2. Reinstall into `.venv`, run the full suite: `.venv/bin/python -m pytest tests/ -q`.
3. Spot-check benchmarks (`BENCHMARKS.md` procedure) for regressions.
4. Regenerate the lockfile from the now-tested environment:
   `.venv/bin/python -m pip freeze` filtered to the runtime+test closure,
   exact `==` pins, header date/Python/platform updated, `pypdf` kept as
   a commented optional.
5. Run `./scripts/verify_release.sh` end-to-end.
6. Record the change in `CHANGELOG.md`; commit lockfile + floors together.

Never edit a pin in `requirements-lock.txt` by hand to a version that has
not been installed and tested — the lockfile is a record of a tested
environment, not a wish list.

## Rolling back dependencies

```bash
git revert <upgrade-commit>        # or: git checkout <prev-release> -- requirements-lock.txt requirements.txt pyproject.toml
rm -rf .venv
python3 -m venv .venv
.venv/bin/pip install -r requirements-lock.txt
.venv/bin/python -m pytest tests/ -q
```

The lockfile at the previous release is the known-good set; reinstalling
it (and re-running the suite) restores the previous tested behaviour.
Application data is unaffected by dependency rollback, but check
`DATABASE.md` before downgrading across a schema change.

## Long-term restoration checklist

For a future maintainer resurrecting this project, in order:

- [ ] Obtain Python 3.11–3.13 (3.12 preferred) for the target OS.
- [ ] `git clone` / unpack the project; confirm `requirements-lock.txt` present.
- [ ] `python3 -m venv .venv && .venv/bin/pip install -r requirements-lock.txt`
      (offline: build a wheelhouse first — see above).
- [ ] `.venv/bin/python scripts/diagnose.py` — versions match the lockfile.
- [ ] `SKIP_TESTS=1 ./scripts/verify_release.sh`, then full
      `./scripts/verify_release.sh` (includes the test suite).
- [ ] Confirm the three version strings match (see Version verification).
- [ ] Restore `data/equity_insights.db` from backup if applicable; verify with
      `scripts/diagnose.py` (`schema_version`, `integrity: ok`) and follow
      `DATABASE.md` for backup/restore.
- [ ] Confirm `regulatory_packages/` present and note the active package
      id from `scripts/diagnose.py`; remember package targets are data
      (`regulatory_packages/*.json`) with their own provenance
      (`REGULATORY_SOURCES.md`) — re-verify currency before relying on them.
- [ ] `./scripts/run.sh` and smoke-test http://127.0.0.1:8000 offline.
