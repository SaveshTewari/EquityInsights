# EquityLens Project Handover

Status: v0.1.0 vertical slice (see CHANGELOG). This file is maintained by the
lead integrator so a future developer/agent can continue without prior
conversation context.

Verified release state (2026-12-14, v0.2.0): full suite green (see
CHANGELOG/BENCHMARKS for exact count); live uvicorn smoke OK including v0.2
endpoints. Regulatory package `za-ee-sectoral-targets-2025` (234 verified
Gazette 52514 targets) is **activated**; the EAP package
`za-eea8-eap-2024q3` is `activation_ready:false` by design (CEE cross-tabs
`not_retrieved` — see REGULATORY_SOURCES.md). v0.2 benchmarks in
`BENCHMARKS.md` vs v0.1 baseline. Launch: `./scripts/run.sh` →
http://127.0.0.1:8000. Database schema v2 (`PRAGMA user_version=2`);
backups/restore incl. legacy v0.1 files: see DATABASE.md.

## Run / test / install
```bash
./scripts/install.sh
./scripts/run.sh        # http://127.0.0.1:8000
.venv/bin/python -m pytest tests/ -q
```

## Regulatory package updates
Drop a validated package JSON into `regulatory_packages/`, check
`GET /api/regulatory/packages`, activate via UI/API
(`POST /api/regulatory/{id}/activate`). Incomplete/unverified packages are
refused activation by design. Rollback: `POST /api/regulatory/rollback`.
Provenance and honest retrieval status: `REGULATORY_SOURCES.md`.

## Database backup / restore
```bash
cp data/equitylens.db data/backup-$(date +%F).db   # backup (stop app or use sqlite3 .backup)
cp data/backup-YYYY-MM-DD.db data/equitylens.db    # restore
```

## Known limitations (v0.1)
- Regulatory extraction completeness depends on official-document retrieval;
  see REGULATORY_SOURCES.md before trusting any activated package.
- Monte Carlo promotions are deterministic; recruitment Gaussian (no
  seasonality) unless base assumptions vary per period.
- No CSV import wizard yet (API + synthetic datasets only); succession
  module is represented via promotion/training capacity, not a full
  succession planner. See ROADMAP.md.

## Next priorities
1. Verify/complete Gazette 52514/52515 target extraction; activate only when verified.
2. CSV import with preview + duplicate detection.
3. Evidence register for reasonable-grounds documentation (human review).
4. PeopleLens/TalentLens read-only integration interfaces.
