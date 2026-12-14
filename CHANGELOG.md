# Changelog

## 0.2.0 — 2026-12-14
- Regulatory: 234-target package re-verified (checksums + Male+Female=Total);
  Amendment Act commencement retrieved (Proc. 231 of 2024, Gazette 51684 —
  s15A commenced 1 Jan 2025, `effective_date` filled); EAP reference package
  shipped honestly incomplete (16 verified QLFS Q3 2024 marginals + 116
  `not_retrieved` cross-tab stubs; CEE race×gender profile not retrieved);
  currency indicators, package comparison, source-file integrity checks;
  litigation documented (Part B unresolved).
- Data engineering: CSV templates (snapshot/movements), preview-before-commit,
  transactional imports with rollback, duplicate/PII/formula validation,
  dataset comparison, versioned export + PeopleLens/TalentLens contract.
- Database: schema v2 (datasets, snapshots, scenario archiving, retention
  purge), v1→v2 migration preserving rows, verified backups (SHA-256),
  safe restore with pre-restore snapshot, legacy v0.1 backups restorable.
- Succession module: retirement exposure, pipeline coverage ratios,
  bottlenecks, internal-fill vs external recruitment, training investment.
- EE evidence register: 9 grounded categories, audit trail, completeness,
  expiry, exportable human-review reports (never a legal conclusion).
- Advanced stats: transition matrices with conservation, Poisson/NegBin
  recruitment, stochastic promotions, staffing-shortfall probabilities,
  ranked sensitivity, backtesting + calibration diagnostics. Default RNG
  stream bit-identical to v0.1.0 (golden-run tested).
- Security remediation: whitespace/control CSV-injection guard, redaction,
  small-group suppression without label leakage, EE query budget (429),
  visible-only labelled EE denominator (differencing leak closed), audit
  events, restore path defence, JS escaping.
- UI: Import Wizard, Datasets, Succession, Evidence, Backup & Restore,
  Executive Report sections — every control wired to a real endpoint.
- QA: +69 independent v0.2 tests; benchmarks vs v0.1 baseline in BENCHMARKS.md.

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
