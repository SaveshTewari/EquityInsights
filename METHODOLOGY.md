# EquityLens Methodology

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

## Known limitations
- Aggregate flows only; no individual-level modelling (by design).
- Promotion training demand is proxied by promotion counts.
- Gaussian recruitment ignores seasonality and labour-market regimes unless
  encoded in the base assumption per period.
- Regulatory targets only as good as the activated package's verification
  status; incomplete packages refuse activation.
