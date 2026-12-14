# Changelog

## 0.1.0 — 2026-12-14
- Reconciled deterministic workforce engine (exits, promotions, recruitment).
- Financial projection (remuneration, recruitment, onboarding, training,
  replacement; ZAR default, per-period inflation).
- Feasibility assessment with binding constraints and 4-state status.
- Scenario presets + side-by-side comparison API.
- Reproducible Monte Carlo (Binomial exits, P5/P50/P95, seeded, capped,
  cancellable) and one-at-a-time sensitivity.
- Regulatory package schema validation, checksums, activation/rollback
  registry; honest provenance documentation.
- Synthetic demonstration datasets (hospitality ~350, plus 6 test shapes).
- FastAPI + SQLite app with offline server-rendered UI and methodology
  inspector.
- Independent QA test suite and security review (see SECURITY.md,
  BENCHMARKS.md).
