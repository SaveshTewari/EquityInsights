# Equity Insights Roadmap (post-v0.3.0, manual evaluation phase)

1. **Regulatory watch** — monitor NEASA/Sakeliga Part B outcome, any
   corrections to Gazettes 52514/52515, and encode the QLFS Q3 2025 EAP
   vintage (CEE 26th Annual Report already retrieved) when evaluation
   requires it. Re-run `scripts/verify_release.sh` after any package change.
2. **Dependency maintenance** — annual lockfile refresh per
   REPRODUCIBILITY.md; run `pip-audit` when online.
3. **Privacy hardening (optional)** — if multi-operator use ever happens:
   authenticated per-user disclosure budgets (auth exists; budgets are
   keyed by client string today).
4. **Empirical calibration remains open.** Dashboard examples and regression
   tests use synthetic data to check calculations. The rolling backtest
   scores a last-value baseline by default and optionally compares a
   seasonal forecast against it. These comparisons cannot establish the
   accuracy of the workforce flow model. Empirical evaluation requires operator-supplied
   aggregate history, recorded forecast origins and independently observed
   outcomes. No such evaluation has been performed.
5. **PeopleLens/TalentLens consumers** — read-only integration against
   `equity-insights-integration/1.1` when those projects need it; Equity Insights
   must remain independently usable.
6. **Correlated-shock refinement** — regime-switching shocks only if
   evaluation shows practical value; current AR(1) model is documented.
