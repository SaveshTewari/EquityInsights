# Equity Insights Methodology

Every metric exposed by the UI/API methodology inspector carries: definition,
formula, inputs, denominator, assumptions, methodology version, dataset
version, interpretation and limitations. Summary:

## Workforce flow (deterministic)
Per period and occupational level:
`closing = opening − (voluntary + involuntary + retirement exits) − promotions_out + promotions_in + hires`
Exits = opening × rate. Promotions are applied from the post-exit pool and
must not exceed availability. Rates are fractions of opening headcount;
their sum must be ≤ 1. Monthly/quarterly/annual periodicity is the caller's
choice — rates must match the period length.

## Representation share
`share(level) = headcount(level) / total headcount`. Zero denominator → 0.0
with the limitation displayed. Representation gaps are descriptive
differences versus a published package target, never a legal finding.

## Financial projection
Remuneration uses closing headcount × salary (period-0 prices) inflated by
`(1+inflation)^period`. Recruitment/onboarding charged per hire; training
per closing employee; replacement per exit. All assumptions editable; ZAR
default currency, configurable string.

## Feasibility
Hard checks per period: recruitment ≤ cap, promotions ≤ cap, budget ≤ cap
(vs financial projection), total headcount within [min,max], promotion
training demand ≤ training capacity. Any failure → `infeasible` with binding
constraints named. Missing dimensions → `conditionally_feasible` (or
`insufficient_information` if nothing is supplied). All six dimensions
supplied and passing → `feasible`.

## Monte Carlo
Per simulation: effective exit rate ~ Normal(base, turnover_sd) clipped to
[0,1] (proportionally rescaled if components sum > 1), split by base-rate
proportions; exits ~ Binomial(round(opening), p) — defensible for independent
employee departures. Recruitment ~ Normal(base, sd_fraction×base), rounded,
floored at 0. Promotions deterministic, clipped to availability (known
limitation). Percentiles P5/P50/P95 by linear interpolation. Modelled
probabilities are *not* empirically validated predictions. Hard caps:
10,000 sims, 120 periods; seeds recorded for reproduction.

## Transition matrices (v0.2)
Row-stochastic matrices over occupational states plus an `EXIT` sink;
`apply_transitions` is an expectation operator (fractional counts allowed)
and conserves total mass including EXIT exactly. Rows must sum to 1 (±1e-6).

## Recruitment distributions (v0.2)
Opt-in per Monte Carlo run: Gaussian (v0.1 default, RNG stream unchanged),
Poisson (variance = mean; natural for independent hiring counts), or
negative binomial via Gamma–Poisson mixture (overdispersed demand;
variance = mean + mean²/dispersion). Base hire 0 stays 0. Stochastic
promotions (opt-in) draw Gaussian counts clipped to post-exit availability.
Noise remains independent across levels/periods — no autocorrelation or
common shocks (documented limitation, not hidden).

## Backtesting & calibration (v0.2)
MAE/RMSE/MAPE (non-zero actuals only)/bias against realised totals;
calibration diagnostics report empirical percentile rank of the actual
final total within the simulated distribution.

## Succession coverage (v0.2)
Per level: `coverage = (promotions_in × readiness_rate) / (cumulative
retirements + max(0, opening − closing))`, capped at 99.0 for display;
readiness rate is an explicit user assumption, not measured data. The
denominator is a conservative demand proxy, not an accounting identity.

## EE shares & disclosure (v0.2)
Representation shares use a **visible-only denominator** when any group in
the level is suppressed (labelled `share_denominator`), so suppressed
counts cannot be derived by subtraction. A per-app query budget (20/min)
bounds repeated-query differencing. Aggregate descriptive only.

## Correlated shocks (v0.3, opt-in)
Common AR(1) factor `z_t` (persistence φ) mixed with per-level idiosyncratic
noise at correlation ρ: `s = √ρ·z + √(1−ρ)·e` (cross-level correlation ρ,
per-level lag-1 ρφ). Applied to turnover centre, retirement component and
recruitment multiplier (clipped [0,3]); optional duration limit. Disabled
(or all-zero SDs) consumes **zero** RNG draws — v0.2 streams bit-identical.

## Calibration (v0.3)
Rolling-origin evaluation trains only on `history[:origin]` copies (leakage
asserted); skill score vs naive `1 − RMSE_model/RMSE_naive`. Turnover
parameters are pooled `Σexits/Σopening` with minimum-sample warnings.
Mechanics validated on synthetic data ≠ empirical predictive validity.

## Known limitations
- Aggregate flows only; no individual-level modelling (by design).
- Promotion training demand is proxied by promotion counts.
- Gaussian recruitment ignores seasonality and labour-market regimes unless
  encoded in the base assumption per period.
- Regulatory targets only as good as the activated package's verification
  status; incomplete packages refuse activation.
