"""Monte Carlo workforce simulation.

Method
------
Each simulation independently evolves the workforce for ``n_periods``
periods, using the same base ``PeriodAssumptions`` every period. Within a
period the flow order mirrors :func:`equitylens.core.workforce.forecast_workforce`:
exits first, then promotions, then recruitment.

* **Binomial exits.** Headcount is a count of people, and (in this aggregate
  model) each person exits independently with the period exit probability,
  so the number of exits from a level is naturally
  ``Binomial(n=round(opening_level), p=effective_exit_rate)``. This keeps
  exits integer-valued, bounded by the people present, and gives the
  variance ``n * p * (1 - p)`` that a deterministic fractional flow lacks.
  Opening headcounts are rounded to the nearest integer for the Binomial
  draw (``round`` / banker's rounding at exactly ``.5``), because a
  Binomial ``n`` must be an integer; the evolving simulated state is
  integer thereafter.
* **Gaussian rate perturbation.** The effective *total* exit rate for a
  level in a period is drawn as
  ``clip(N(sum_base_exit_rates, turnover_sd), 0, 1)``. The Gaussian is a
  convenient symmetric model for estimation/assumption uncertainty around
  the base rate. Because a Gaussian is unbounded, the draw is clipped to
  ``[0, 1]``; the voluntary / involuntary / retirement components are then
  obtained by splitting the perturbed total in proportion to the base
  rates (equivalently, proportional rescaling of the base components to
  the perturbed total, so their sum is the clipped total and can never
  exceed 1 -- proportional rescaling if sum>1). Only the total drives the
  headcount evolution, since every exit category leaves the workforce.
  If the base exit-rate sum is 0, there are no exits.
* **Gaussian recruitment (default).** Hires per level are
  ``max(0, round(N(base_hire, recruitment_sd_fraction * base_hire)))``:
  a Gaussian centred on the planned hires with standard deviation
  proportional to planned hires, rounded to whole people and floored at
  zero (negative recruitment is meaningless). A planned hire of exactly
  0 stays 0.
* **Poisson / negative-binomial recruitment (opt-in, v0.2).**
  ``recruitment_distribution="poisson"`` draws hires as
  ``Poisson(base_hire)``: the mean is preserved (planned hires) and the
  variance equals the mean, the natural benchmark when hires are a
  *count* of arrivals rather than a continuous quantity with an
  arbitrary proportional SD. ``recruitment_distribution="negbin"``
  draws hires from a Gamma--Poisson mixture,
  ``lam ~ Gamma(shape=negbin_dispersion, scale=base_hire/negbin_dispersion)``
  then ``hires ~ Poisson(lam)``. The marginal mean is still
  ``base_hire`` but the variance is
  ``base_hire + base_hire**2 / negbin_dispersion`` -- *overdispersed*
  relative to Poisson -- which models unobserved heterogeneity in
  hiring demand across periods/levels (campaigns, freezes, approval
  delays) that a single Poisson rate cannot express; as dispersion
  grows the variance tends back to the Poisson variance. A planned
  hire of 0 stays 0 under both (no draw). These options ignore
  ``recruitment_sd_fraction``, which is only the Gaussian SD.
* **Deterministic, clipped promotions (default).** Promotion counts
  from the base assumptions are applied sequentially, in dict order,
  each clipped to the post-exit people available at the source level.
  Promotions move people between levels and never change total
  headcount.
* **Stochastic promotions (opt-in, v0.2).** With
  ``stochastic_promotions=True`` each promotion count is drawn as
  ``max(0, round(N(base, promotion_sd_fraction * base)))`` (independent
  per promotion, period and simulation) and then clipped to post-exit
  availability by the same sequential path as the deterministic
  default. A base count of 0 stays 0 (no draw), matching the existing
  skip for non-positive moves.
* **Correlated shocks (opt-in, v0.3).** With ``shock=ShockConfig(
  enabled=True, ...)`` each simulation first draws a shock path from
  :mod:`equitylens.stats.shocks` -- an AR(1) common factor mixed with
  per-level idiosyncratic shocks (cross-level correlation ``rho``,
  persistence ``phi``, optionally active for only the first
  ``duration_periods`` periods) -- and the combined shock for a
  level/period then (a) shifts the exit-rate centre additively by
  ``turnover_shock_sd * s``, (b) shifts the retirement component by
  ``retirement_shock_sd * s`` (floored at 0 before entering the
  centre), and (c) multiplies planned hires by
  ``exp(recruitment_shock_sd_fraction * s)`` clipped to ``[0, 3]``
  before the hire draw (Gaussian, Poisson and negative-binomial
  alike).  A positive shock is a high-churn/high-activity period: it
  raises exits *and* hires.  Expansion/contraction uncertainty is
  exactly this recruitment-plus-turnover combination; promotions are
  not shocked.  See ``shocks.py`` for the model and limitations.

Labelled limitations
--------------------
* Promotions are deterministic counts clipped to post-exit availability
  by default: no randomness in promotion timing, eligibility or
  success (the opt-in stochastic-promotions draw adds independent
  Gaussian count noise only -- still no eligibility heterogeneity,
  no correlation with exits/recruitment, and no common shocks), and
  clipping is sequential (an earlier promotion into a level can
  supply a later promotion out of it within the same period), unlike
  the deterministic core engine which validates all promotion
  outflows against the post-exit snapshot and raises if they exceed
  it.
* Exit-rate, recruitment and (opt-in) promotion perturbations are
  independent across levels, periods and simulations by default: no
  autocorrelation, no common shocks, and no correlation between
  turnover and recruitment or with promotions.  The opt-in v0.3
  shocks (above) add one common factor per simulation -- turnover,
  retirement and recruitment then move together within a level/period
  by construction, and promotions remain unshocked -- but they still
  add no eligibility heterogeneity and no dependence beyond that
  single factor (and, when ``rho=0``, no cross-level dependence).
  The Poisson/negative-binomial choices change the *marginal*
  hiring distribution only; they do not add any dependence structure.
* Rates are perturbed with a Gaussian and then clipped, so a clipped draw
  piles probability mass at 0 or 1 rather than following a distribution
  genuinely supported on ``[0, 1]`` (e.g. a Beta distribution).
* Simulated headcounts are integers (opening counts and promotion counts
  are rounded), while the deterministic core engine works in fractional
  floats, so mean simulated outcomes approximate -- but need not exactly
  equal -- the deterministic baseline even with zero perturbation SDs.
* The deterministic baseline is taken from ``forecast_workforce`` when
  the core engine accepts the assumptions. If the core engine rejects
  them *only* for constraints the Monte Carlo layer is specified to
  absorb by clipping/rescaling (exit-rate sum above 1, or promotion
  outflow above the post-exit pool), a local float calculation mirroring
  the core flow order with proportional rate rescaling and sequential
  promotion clipping is used instead, so oversized promotions still
  simulate (clipped) rather than aborting the whole run.

Reproducibility: a single ``numpy.random.default_rng(seed)`` (PCG64)
stream drives every draw, so the same seed reproduces identical results.

RNG-stream compatibility (v0.2/v0.3): the new options are purely
additive.  With ``recruitment_distribution="gaussian"`` (the default)
and ``stochastic_promotions=False`` (the default) the code takes
exactly the v0.1 draw paths -- same draws, in the same order, with no
extra draws consumed -- so seeded results are bit-identical to v0.1.
Non-default distributions/promotions draw from the same single stream
but necessarily diverge from the v0.1 sequence.  Likewise shocks are
bit-identical to the pre-v0.3 engine whenever ``shock`` is ``None``,
``enabled=False``, or enabled with all three shock SDs equal to 0:
zero extra draws are consumed in those cases.  Enabled shocks with a
positive SD draw the whole path for a simulation from the same
stream (before that simulation's period loop), unless a non-zero
``seed_offset`` selects a dedicated shock stream (see ``shocks.py``).
"""

from __future__ import annotations

import copy
import dataclasses
import math
import numbers
import threading
from collections.abc import Mapping
from typing import Optional

import numpy as np

from equitylens.core.workforce import PeriodAssumptions, forecast_workforce
from equitylens.stats.shocks import ShockConfig, draw_shock_path, validate_shock_config

__all__ = [
    "SimulationConfig",
    "PeriodDistribution",
    "SimulationResult",
    "SimulationCancelled",
    "simulate_workforce",
    "sensitivity_analysis",
    "sensitivity_ranking",
]

_ALLOWED_RECRUITMENT_DISTRIBUTIONS = ("gaussian", "poisson", "negbin")


class SimulationCancelled(RuntimeError):
    """Raised when the ``cancel_event`` passed to a simulation is set.

    The event is polled every 50 simulations (including before the first
    one); when it is set the run aborts and no partial result is returned.
    """


@dataclasses.dataclass
class SimulationConfig:
    """Configuration for :func:`simulate_workforce`.

    The v0.2 fields default to the exact v0.1 behaviour:
    ``stochastic_promotions=False`` keeps deterministic clipped
    promotion counts, and ``recruitment_distribution="gaussian"``
    keeps the Gaussian recruitment draw (and the v0.1 RNG stream).
    ``promotion_sd_fraction`` is only used when
    ``stochastic_promotions`` is true; ``negbin_dispersion`` is only
    used when ``recruitment_distribution="negbin"``.  ``shock=None``
    (the default) disables correlated shocks entirely and preserves
    the pre-v0.3 RNG stream exactly; see ``equitylens.stats.shocks``.
    """

    n_sims: int = 500
    seed: int = 42
    turnover_sd: float = 0.02
    recruitment_sd_fraction: float = 0.15
    n_periods: int = 12
    stochastic_promotions: bool = False
    promotion_sd_fraction: float = 0.25
    recruitment_distribution: str = "gaussian"
    negbin_dispersion: float = 2.0
    shock: ShockConfig | None = None


@dataclasses.dataclass
class PeriodDistribution:
    """Percentile summary of closing headcount for one simulated period."""

    index: int
    closing_total_p5: float
    closing_total_p50: float
    closing_total_p95: float
    closing_total_mean: float
    closing_total_std: float
    by_level_p5: dict[str, float]
    by_level_p50: dict[str, float]
    by_level_p95: dict[str, float]


@dataclasses.dataclass
class SimulationResult:
    """Result of :func:`simulate_workforce`."""

    n_sims: int
    seed: int
    n_periods: int
    periods: list[PeriodDistribution]
    deterministic_closing_by_level: dict[str, float]
    deterministic_closing_total: float

    def __post_init__(self) -> None:
        # Raw simulated closing totals per period (inner list per
        # simulation), backing probability_at_least(). Stored as plain
        # attributes (not dataclass fields) so the public field list is
        # exactly the six fields documented above. simulate_workforce()
        # populates them on the returned instance; a manually constructed
        # result gets empty lists and probability_at_least() falls back
        # to the period mean.
        if not hasattr(self, "_closing_totals"):
            self._closing_totals: list[list[float]] = []
        self._closing_totals_by_period = self._closing_totals

    def _resolve_period_index(self, period_index: int) -> int:
        """Normalise ``period_index`` (``-1`` = final) or raise IndexError."""
        if isinstance(period_index, bool) or not isinstance(period_index, numbers.Integral):
            raise TypeError(f"period_index must be an integer, got {period_index!r}.")
        n_periods = len(self.periods)
        if n_periods == 0:
            raise IndexError("SimulationResult has no periods.")
        idx = int(period_index) + n_periods if period_index < 0 else int(period_index)
        if idx < 0 or idx >= n_periods:
            raise IndexError(
                f"period_index {period_index!r} out of range for {n_periods} period(s)."
            )
        return idx

    def _raw_row(self, idx: int):
        """Stored raw closing totals for period ``idx``, or None."""
        raw = getattr(self, "_closing_totals", None)
        if raw is None or idx >= len(raw) or len(raw[idx]) == 0:
            raw = getattr(self, "_closing_totals_by_period", None)
        if raw is not None and idx < len(raw) and len(raw[idx]) > 0:
            return raw[idx]
        return None

    def probability_at_least(self, target_total: float, period_index: int = -1) -> float:
        """Empirical fraction of simulations with closing total >= target.

        ``period_index`` follows normal Python indexing (``-1`` is the
        final period). Uses the stored raw per-simulation closing totals;
        for a manually constructed result without raw totals it falls back
        to comparing the period mean with the target (1.0/0.0), which is
        only a coarse stand-in for the empirical fraction.
        """
        idx = self._resolve_period_index(period_index)
        target = _finite_real(target_total, "target_total")
        row = self._raw_row(idx)
        if row is not None:
            hits = sum(1 for value in row if float(value) >= target)
            return float(hits / len(row))
        return 1.0 if self.periods[idx].closing_total_mean >= target else 0.0

    def probability_below(self, threshold: float, period_index: int = -1) -> float:
        """Empirical fraction of simulations with closing total < threshold.

        Mirror of :meth:`probability_at_least` (strict inequality, so
        ``probability_below(t) + probability_at_least(t) == 1.0`` for a
        result with raw totals). ``period_index`` follows normal Python
        indexing (``-1`` is the final period). Uses the stored raw
        per-simulation closing totals; for a manually constructed result
        without raw totals it falls back to comparing the period mean
        with the threshold (1.0 if mean < threshold else 0.0), the same
        coarse mean-compare stand-in as :meth:`probability_at_least`.
        """
        idx = self._resolve_period_index(period_index)
        target = _finite_real(threshold, "threshold")
        row = self._raw_row(idx)
        if row is not None:
            hits = sum(1 for value in row if float(value) < target)
            return float(hits / len(row))
        return 1.0 if self.periods[idx].closing_total_mean < target else 0.0


# --------------------------------------------------------------------------
# Validation helpers
# --------------------------------------------------------------------------

_ALLOWED_SENSITIVITY_PARAMS = (
    "voluntary_turnover_rate",
    "involuntary_turnover_rate",
    "retirement_rate",
)


def _finite_real(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise ValueError(f"{name} must be a real number, got {value!r}.")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite, got {result!r}.")
    return result


def _check_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, numbers.Integral):
        raise ValueError(f"{name} must be an integer, got {value!r}.")
    return int(value)


def _check_level_name(key: object, name: str) -> str:
    if not isinstance(key, str) or key == "":
        raise ValueError(f"{name} level names must be non-empty strings, got {key!r}.")
    return key


def _validate_inputs(
    opening: dict[str, float],
    base: PeriodAssumptions,
    config: SimulationConfig,
) -> tuple[list[str], dict[str, float], float, float, float, dict[str, float], list[tuple[tuple[str, str], float]], int, int, int, float, float, bool, float, str, float, ShockConfig | None]:
    """Validate all inputs, returning captured copies.

    Returns (levels, opening_floats, voluntary, involuntary, retirement,
    recruitment, promotions_items, n_sims, seed, n_periods, turnover_sd,
    recruitment_sd_fraction, stochastic_promotions,
    promotion_sd_fraction, recruitment_distribution, negbin_dispersion,
    shock).  ``shock`` is a normalised ``ShockConfig`` copy (or ``None``
    when absent/disabled-by-omission).
    Capturing values up front means later code never re-reads (and
    cannot be affected by mutation of) ``base``. The v0.2/v0.3 config
    fields are read via ``getattr`` defaults, so a duck-typed config
    carrying only the v0.1 fields still validates (with v0.1
    behaviour).  ``recruitment_distribution`` and ``shock`` are
    validated here, i.e. in :func:`simulate_workforce` before any draw
    is made.
    """
    if config is None:
        raise ValueError("config must be a SimulationConfig, got None.")
    try:
        n_sims = _check_int(config.n_sims, "config.n_sims")
        seed = _check_int(config.seed, "config.seed")
        n_periods = _check_int(config.n_periods, "config.n_periods")
        turnover_sd = _finite_real(config.turnover_sd, "config.turnover_sd")
        recruitment_sd_fraction = _finite_real(
            config.recruitment_sd_fraction, "config.recruitment_sd_fraction"
        )
    except AttributeError as exc:
        raise ValueError(
            "config must be a SimulationConfig with n_sims, seed, turnover_sd, "
            "recruitment_sd_fraction and n_periods attributes."
        ) from exc
    if not (1 <= n_sims <= 10000):
        raise ValueError(f"config.n_sims must be within [1, 10000], got {n_sims!r}.")
    if not (1 <= n_periods <= 120):
        raise ValueError(f"config.n_periods must be within [1, 120], got {n_periods!r}.")
    if seed < 0:
        raise ValueError(f"config.seed must be non-negative, got {seed!r}.")
    if turnover_sd < 0.0:
        raise ValueError(f"config.turnover_sd must be >= 0, got {turnover_sd!r}.")
    if recruitment_sd_fraction < 0.0:
        raise ValueError(
            f"config.recruitment_sd_fraction must be >= 0, got {recruitment_sd_fraction!r}."
        )
    # v0.2 fields, with v0.1 defaults for configs that predate them.
    stochastic_promotions_raw = getattr(config, "stochastic_promotions", False)
    if not isinstance(stochastic_promotions_raw, bool):
        raise ValueError(
            f"config.stochastic_promotions must be a bool, got {stochastic_promotions_raw!r}."
        )
    stochastic_promotions = bool(stochastic_promotions_raw)
    promotion_sd_fraction = _finite_real(
        getattr(config, "promotion_sd_fraction", 0.25), "config.promotion_sd_fraction"
    )
    if promotion_sd_fraction < 0.0:
        raise ValueError(
            f"config.promotion_sd_fraction must be >= 0, got {promotion_sd_fraction!r}."
        )
    recruitment_distribution = getattr(config, "recruitment_distribution", "gaussian")
    if not isinstance(recruitment_distribution, str) or recruitment_distribution not in _ALLOWED_RECRUITMENT_DISTRIBUTIONS:
        raise ValueError(
            f"config.recruitment_distribution must be one of "
            f"{_ALLOWED_RECRUITMENT_DISTRIBUTIONS!r}, got {recruitment_distribution!r}."
        )
    negbin_dispersion = _finite_real(
        getattr(config, "negbin_dispersion", 2.0), "config.negbin_dispersion"
    )
    if negbin_dispersion <= 0.0:
        raise ValueError(
            f"config.negbin_dispersion must be > 0, got {negbin_dispersion!r}."
        )
    # v0.3 shock field, getattr-defensive for configs predating it.
    # Validated whenever present (even when disabled) and normalised
    # into a captured copy, before any draw is made.
    shock_raw = getattr(config, "shock", None)
    shock: ShockConfig | None = None
    if shock_raw is not None:
        shock_errors = validate_shock_config(shock_raw)
        if shock_errors:
            raise ValueError(
                f"config.shock is invalid: {shock_errors!r}."
            )
        shock_duration = getattr(shock_raw, "duration_periods", None)
        shock = ShockConfig(
            enabled=bool(getattr(shock_raw, "enabled", False)),
            turnover_shock_sd=float(
                getattr(shock_raw, "turnover_shock_sd", 0.0)
            ),
            recruitment_shock_sd_fraction=float(
                getattr(shock_raw, "recruitment_shock_sd_fraction", 0.0)
            ),
            retirement_shock_sd=float(
                getattr(shock_raw, "retirement_shock_sd", 0.0)
            ),
            persistence=float(getattr(shock_raw, "persistence", 0.0)),
            duration_periods=(
                None if shock_duration is None else int(shock_duration)
            ),
            cross_level_correlation=float(
                getattr(shock_raw, "cross_level_correlation", 0.0)
            ),
            seed_offset=int(getattr(shock_raw, "seed_offset", 0)),
        )
        if (
            shock.enabled
            and shock.seed_offset != 0
            and (
                shock.turnover_shock_sd > 0.0
                or shock.recruitment_shock_sd_fraction > 0.0
                or shock.retirement_shock_sd > 0.0
            )
            and seed + shock.seed_offset < 0
        ):
            raise ValueError(
                f"config.seed + config.shock.seed_offset must be >= 0 for a "
                f"dedicated shock stream, got {seed + shock.seed_offset!r}."
            )

    if not isinstance(opening, Mapping):
        raise ValueError(f"opening must be a dict mapping level names to counts, got {opening!r}.")
    opening_floats: dict[str, float] = {}
    for level, count in opening.items():
        _check_level_name(level, "opening")
        value = _finite_real(count, f"opening[{level!r}]")
        if value < 0.0:
            raise ValueError(f"opening[{level!r}] must be >= 0, got {value!r}.")
        opening_floats[level] = value

    if base is None:
        raise ValueError("base must be a PeriodAssumptions, got None.")
    try:
        voluntary_raw = base.voluntary_turnover_rate
        involuntary_raw = base.involuntary_turnover_rate
        retirement_raw = base.retirement_rate
        recruitment_raw = base.recruitment_by_level
        promotions_raw = base.promotions
    except AttributeError as exc:
        raise ValueError(
            "base must be a PeriodAssumptions with voluntary_turnover_rate, "
            "involuntary_turnover_rate, retirement_rate, recruitment_by_level "
            "and promotions attributes."
        ) from exc

    voluntary = _finite_real(voluntary_raw, "base.voluntary_turnover_rate")
    involuntary = _finite_real(involuntary_raw, "base.involuntary_turnover_rate")
    retirement = _finite_real(retirement_raw, "base.retirement_rate")
    for rate_name, rate in (
        ("voluntary_turnover_rate", voluntary),
        ("involuntary_turnover_rate", involuntary),
        ("retirement_rate", retirement),
    ):
        if rate < 0.0 or rate > 1.0:
            raise ValueError(f"base.{rate_name} must be within [0, 1], got {rate!r}.")

    if recruitment_raw is None:
        recruitment_raw = {}
    if not isinstance(recruitment_raw, Mapping):
        raise ValueError(
            f"base.recruitment_by_level must be a dict mapping level names to counts, "
            f"got {recruitment_raw!r}."
        )
    recruitment: dict[str, float] = {}
    for level, count in recruitment_raw.items():
        _check_level_name(level, "base.recruitment_by_level")
        value = _finite_real(count, f"base.recruitment_by_level[{level!r}]")
        if value < 0.0:
            raise ValueError(f"base.recruitment_by_level[{level!r}] must be >= 0, got {value!r}.")
        recruitment[level] = value

    if promotions_raw is None:
        promotions_raw = {}
    if not isinstance(promotions_raw, Mapping):
        raise ValueError(
            f"base.promotions must be a dict mapping (from_level, to_level) tuples to counts, "
            f"got {promotions_raw!r}."
        )
    promotions_items: list[tuple[tuple[str, str], float]] = []
    for key, amount_raw in promotions_raw.items():
        if not isinstance(key, tuple) or len(key) != 2:
            raise ValueError(
                f"base.promotions keys must be (from_level, to_level) tuples, got {key!r}."
            )
        src = _check_level_name(key[0], "base.promotions")
        dst = _check_level_name(key[1], "base.promotions")
        if src == dst:
            raise ValueError(f"base.promotions: promotion from {src!r} to itself is not allowed.")
        amount = _finite_real(amount_raw, f"base.promotions[{key!r}]")
        if amount < 0.0:
            raise ValueError(f"base.promotions[{key!r}] must be >= 0, got {amount!r}.")
        promotions_items.append(((src, dst), amount))

    # Level universe, matching the core engine's deterministic order:
    # opening levels, then recruitment levels, then promotion endpoints
    # (source first, then destination).
    levels: list[str] = list(opening_floats.keys())

    def _ensure(level: str) -> None:
        if level not in levels:
            levels.append(level)

    for level in recruitment:
        _ensure(level)
    for (src, dst), _amount in promotions_items:
        _ensure(src)
        _ensure(dst)

    return (
        levels,
        opening_floats,
        voluntary,
        involuntary,
        retirement,
        recruitment,
        promotions_items,
        n_sims,
        seed,
        n_periods,
        turnover_sd,
        recruitment_sd_fraction,
        stochastic_promotions,
        promotion_sd_fraction,
        recruitment_distribution,
        negbin_dispersion,
        shock,
    )


def _fallback_deterministic_closing(
    levels: list[str],
    opening_floats: dict[str, float],
    voluntary: float,
    involuntary: float,
    retirement: float,
    recruitment: dict[str, float],
    promotions_items: list[tuple[tuple[str, str], float]],
    n_periods: int,
) -> tuple[dict[str, float], float]:
    """Float deterministic closing mirroring the core flow order.

    Used only when ``forecast_workforce`` rejects the assumptions for a
    constraint the Monte Carlo layer absorbs by clipping/rescaling
    (exit-rate sum > 1 -> proportional rescaling to sum 1; promotion
    outflow above post-exit availability -> sequential clipping).
    Promotions move floats without rounding here, matching the core
    engine's continuous treatment.
    """
    current: dict[str, float] = {level: float(opening_floats.get(level, 0.0)) for level in levels}
    rate_sum = voluntary + involuntary + retirement
    if rate_sum > 1.0:
        scale = 1.0 / rate_sum
        eff_voluntary, eff_involuntary, eff_retirement = (
            voluntary * scale,
            involuntary * scale,
            retirement * scale,
        )
    else:
        eff_voluntary, eff_involuntary, eff_retirement = voluntary, involuntary, retirement
    total_rate = eff_voluntary + eff_involuntary + eff_retirement

    for _ in range(n_periods):
        closing: dict[str, float] = {}
        for level in levels:
            closing[level] = current[level] * (1.0 - total_rate)
        # Promotions: sequential, clipped to what is currently available.
        for (src, dst), amount in promotions_items:
            move = min(float(amount), closing.get(src, 0.0))
            if move > 0.0:
                closing[src] = closing.get(src, 0.0) - move
                closing[dst] = closing.get(dst, 0.0) + move
        # Recruitment added last.
        for level in levels:
            closing[level] = closing.get(level, 0.0) + float(recruitment.get(level, 0.0))
        current = closing
    total = float(sum(current.values()))
    return dict(current), total


def _deterministic_closing(
    opening: dict[str, float],
    base: PeriodAssumptions,
    levels: list[str],
    opening_floats: dict[str, float],
    voluntary: float,
    involuntary: float,
    retirement: float,
    recruitment: dict[str, float],
    promotions_items: list[tuple[tuple[str, str], float]],
    n_periods: int,
) -> tuple[dict[str, float], float]:
    """Deterministic final closing from the core engine, with fallback."""
    try:
        forecast = forecast_workforce(dict(opening), [base] * n_periods)
    except ValueError:
        # Inputs were already validated above, so a core ValueError here
        # can only be a core-only constraint (exit-rate sum > 1 or
        # promotion outflow exceeding the post-exit pool) that the Monte
        # Carlo layer handles by rescaling/clipping.
        return _fallback_deterministic_closing(
            levels,
            opening_floats,
            voluntary,
            involuntary,
            retirement,
            recruitment,
            promotions_items,
            n_periods,
        )
    records = getattr(forecast, "records", None)
    by_level: object = None
    total: object = None
    if records:
        last = records[-1]
        by_level = getattr(last, "closing_by_level", None)
        total = getattr(last, "closing_total", None)
    if by_level is None:
        by_level = getattr(forecast, "closing_by_level", None)
    if total is None:
        total = getattr(forecast, "closing_total", None)
    if not isinstance(by_level, Mapping):
        # Unexpected shape: fall back rather than fail the whole run.
        return _fallback_deterministic_closing(
            levels,
            opening_floats,
            voluntary,
            involuntary,
            retirement,
            recruitment,
            promotions_items,
            n_periods,
        )
    ordered: dict[str, float] = {}
    for level in levels:
        ordered[level] = float(by_level.get(level, 0.0))
    for level, value in by_level.items():
        if level not in ordered:
            ordered[level] = float(value)
    total_value = float(total) if total is not None else float(sum(ordered.values()))
    return ordered, total_value


def _clone_with_rate(base: PeriodAssumptions, param_name: str, value: float) -> PeriodAssumptions:
    """Return a copy of ``base`` with one rate replaced (dicts copied)."""
    try:
        cloned = dataclasses.replace(base, **{param_name: value})
    except Exception:
        cloned = copy.copy(base)
        setattr(cloned, param_name, value)
    # Copy the mutable dicts so the clone can never alias-mutate the base.
    try:
        cloned_recruitment = getattr(cloned, "recruitment_by_level", None)
        if isinstance(cloned_recruitment, Mapping):
            cloned.recruitment_by_level = dict(cloned_recruitment)
        cloned_promotions = getattr(cloned, "promotions", None)
        if isinstance(cloned_promotions, Mapping):
            cloned.promotions = dict(cloned_promotions)
    except Exception:
        pass
    return cloned


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------

def simulate_workforce(
    opening: dict[str, float],
    base: PeriodAssumptions,
    config: SimulationConfig,
    cancel_event: Optional[threading.Event] = None,
) -> SimulationResult:
    """Simulate workforce evolution stochastically over ``config.n_periods``.

    ``base`` assumptions are repeated every period. Raises ``ValueError``
    for invalid configuration (including a ``recruitment_distribution``
    outside ``{"gaussian", "poisson", "negbin"}`` and an invalid
    ``config.shock``, both checked before any draw), opening counts or
    base assumptions, and :class:`SimulationCancelled` if
    ``cancel_event`` is set when polled (every 50 simulations, starting
    before the first).
    """
    (
        levels,
        opening_floats,
        voluntary,
        involuntary,
        retirement,
        recruitment,
        promotions_items,
        n_sims,
        seed,
        n_periods,
        turnover_sd,
        recruitment_sd_fraction,
        stochastic_promotions,
        promotion_sd_fraction,
        recruitment_distribution,
        negbin_dispersion,
        shock,
    ) = _validate_inputs(opening, base, config)

    deterministic_by_level, deterministic_total = _deterministic_closing(
        opening,
        base,
        levels,
        opening_floats,
        voluntary,
        involuntary,
        retirement,
        recruitment,
        promotions_items,
        n_periods,
    )

    base_exit_sum = voluntary + involuntary + retirement
    rng = np.random.default_rng(seed)

    # v0.3 shocks.  ``shocks_effective`` requires at least one positive
    # SD: an enabled config with all SDs 0 is a mathematical no-op and
    # (by not drawing) stays bit-identical to the pre-v0.3 stream, as
    # do ``shock=None`` / ``enabled=False``.  When effective, each
    # simulation draws its whole shock path first (below); a non-zero
    # ``seed_offset`` selects a dedicated shock stream instead of the
    # main one (validated ``seed + seed_offset >= 0`` in _validate_inputs).
    shock_turnover_sd = shock.turnover_shock_sd if shock is not None else 0.0
    shock_recruitment_sd = (
        shock.recruitment_shock_sd_fraction if shock is not None else 0.0
    )
    shock_retirement_sd = shock.retirement_shock_sd if shock is not None else 0.0
    shocks_effective = bool(
        shock is not None
        and shock.enabled
        and (
            shock_turnover_sd > 0.0
            or shock_recruitment_sd > 0.0
            or shock_retirement_sd > 0.0
        )
    )
    exit_shock_active = bool(
        shocks_effective and (shock_turnover_sd > 0.0 or shock_retirement_sd > 0.0)
    )
    recruitment_shock_active = bool(
        shocks_effective and shock_recruitment_sd > 0.0
    )
    shock_rng = rng
    if shocks_effective and shock is not None and shock.seed_offset != 0:
        shock_rng = np.random.default_rng(seed + shock.seed_offset)

    # Integer starting state: opening rounded to whole people (see module
    # docstring). Levels absent from opening start at 0.
    initial_state: dict[str, int] = {
        level: int(round(float(opening_floats.get(level, 0.0)))) for level in levels
    }
    # Integer promotion moves (counts rounded to whole people), in order.
    promotion_moves: list[tuple[str, str, int]] = [
        (src, dst, int(round(float(amount)))) for (src, dst), amount in promotions_items
    ]

    totals = np.zeros((n_periods, n_sims), dtype=float)
    by_level_samples: dict[str, np.ndarray] = {
        level: np.zeros((n_periods, n_sims), dtype=float) for level in levels
    }

    for sim_index in range(n_sims):
        if (
            cancel_event is not None
            and sim_index % 50 == 0
            and cancel_event.is_set()
        ):
            raise SimulationCancelled(
                f"Simulation cancelled before simulation {sim_index} of {n_sims}."
            )
        # v0.3: draw this simulation's whole shock path before any
        # period draws (only when shocks are effective; otherwise zero
        # extra draws and the legacy stream is preserved exactly).
        shock_by_level: dict[str, list[float]] | None = None
        if shocks_effective:
            shock_by_level = draw_shock_path(
                shock_rng, n_periods, shock, levels=levels
            )["by_level"]
        current: dict[str, int] = dict(initial_state)
        for period_index in range(n_periods):
            # 1. Exits: Binomial(total exits) at the perturbed total rate.
            #    With an active exit shock the centre is the base sum
            #    shifted by turnover_shock_sd * s plus the retirement
            #    component shifted by retirement_shock_sd * s (floored
            #    at 0); the existing Gaussian perturbation / clipping
            #    and Binomial draw then apply unchanged.  Without an
            #    active exit shock the centre is exactly base_exit_sum
            #    and the legacy base-sum guard is preserved, so the
            #    draw sequence is bit-identical to the pre-shock engine.
            for level in levels:
                n_present = int(current[level])
                if n_present <= 0:
                    continue
                if exit_shock_active:
                    shock_s = (
                        float(shock_by_level[level][period_index])
                        if shock_by_level is not None
                        else 0.0
                    )
                    retirement_adj = min(
                        1.0,
                        max(
                            0.0,
                            retirement + shock_retirement_sd * shock_s,
                        ),
                    )
                    exit_centre = (
                        voluntary
                        + involuntary
                        + retirement_adj
                        + shock_turnover_sd * shock_s
                    )
                else:
                    if base_exit_sum <= 0.0:
                        continue
                    exit_centre = base_exit_sum
                if turnover_sd > 0.0:
                    effective_total = float(
                        np.clip(rng.normal(exit_centre, turnover_sd), 0.0, 1.0)
                    )
                else:
                    effective_total = min(1.0, max(0.0, exit_centre))
                if effective_total <= 0.0:
                    continue
                # Proportional split of the perturbed total across the
                # three exit categories (proportional rescaling of the
                # base components; their sum is effective_total <= 1).
                # Only the total affects headcount, as all exits leave.
                # (Guarded for the shock-only case base_exit_sum == 0,
                # where the split is undefined and unused.)
                if base_exit_sum > 0.0:
                    _eff_voluntary = effective_total * (voluntary / base_exit_sum)
                    _eff_involuntary = effective_total * (involuntary / base_exit_sum)
                    _eff_retirement = effective_total * (retirement / base_exit_sum)
                else:
                    _eff_voluntary = 0.0
                    _eff_involuntary = 0.0
                    _eff_retirement = effective_total
                exits = int(rng.binomial(n_present, effective_total))
                if exits > n_present:  # defensive; Binomial cannot exceed n
                    exits = n_present
                current[level] = n_present - exits

            # 2. Promotions: deterministic counts (default) or, opt-in,
            #    Gaussian-drawn counts, sequentially clipped to
            #    post-exit availability at the source level. The
            #    stochastic branch is entirely skipped when off, so the
            #    v0.1 draw sequence is unchanged.
            for src, dst, amount in promotion_moves:
                if amount <= 0:
                    continue
                if stochastic_promotions:
                    drawn = int(
                        round(
                            float(
                                rng.normal(
                                    amount,
                                    promotion_sd_fraction * amount,
                                )
                            )
                        )
                    )
                    amount = drawn if drawn > 0 else 0
                move = min(amount, int(current.get(src, 0)))
                if move > 0:
                    current[src] = int(current.get(src, 0)) - move
                    current[dst] = int(current.get(dst, 0)) + move

            # 3. Recruitment. Gaussian is the v0.1 default path,
            #    preserved exactly in draw order; Poisson and
            #    negative-binomial (Gamma--Poisson) are opt-in.  An
            #    active recruitment shock multiplies the planned hire
            #    by exp(recruitment_shock_sd * s) clipped to [0, 3]
            #    *before* whichever draw path is taken, so the shocked
            #    mean feeds every distribution; without it the adjusted
            #    hire is exactly the base hire and draws are unchanged.
            #    (The exponent is pre-clipped to [-700, 700] only to
            #    avoid overflow; exp() of that is finite and the [0, 3]
            #    clip then applies.)
            for level in levels:
                base_hire = float(recruitment.get(level, 0.0))
                if base_hire <= 0.0:
                    continue
                adjusted_hire = base_hire
                if recruitment_shock_active and shock_by_level is not None:
                    shock_s = float(shock_by_level[level][period_index])
                    exponent = shock_recruitment_sd * shock_s
                    clipped_exponent = min(700.0, max(-700.0, exponent))
                    multiplier = min(3.0, math.exp(clipped_exponent))
                    adjusted_hire = base_hire * multiplier
                if recruitment_distribution == "poisson":
                    hire = int(rng.poisson(adjusted_hire))
                elif recruitment_distribution == "negbin":
                    lam = float(
                        rng.gamma(
                            negbin_dispersion,
                            scale=adjusted_hire / negbin_dispersion,
                        )
                    )
                    hire = int(rng.poisson(lam))
                elif recruitment_sd_fraction > 0.0:
                    hire = int(
                        round(
                            float(
                                rng.normal(
                                    adjusted_hire,
                                    recruitment_sd_fraction * adjusted_hire,
                                )
                            )
                        )
                    )
                else:
                    hire = int(round(adjusted_hire))
                if hire > 0:
                    current[level] = int(current.get(level, 0)) + hire

            closing_total = float(sum(current.values()))
            totals[period_index, sim_index] = closing_total
            for level in levels:
                by_level_samples[level][period_index, sim_index] = float(current[level])

    periods: list[PeriodDistribution] = []
    for period_index in range(n_periods):
        total_p5, total_p50, total_p95 = np.percentile(
            totals[period_index], [5, 50, 95], method="linear"
        )
        by_level_p5: dict[str, float] = {}
        by_level_p50: dict[str, float] = {}
        by_level_p95: dict[str, float] = {}
        for level in levels:
            lvl_p5, lvl_p50, lvl_p95 = np.percentile(
                by_level_samples[level][period_index], [5, 50, 95], method="linear"
            )
            by_level_p5[level] = float(lvl_p5)
            by_level_p50[level] = float(lvl_p50)
            by_level_p95[level] = float(lvl_p95)
        periods.append(
            PeriodDistribution(
                index=period_index,
                closing_total_p5=float(total_p5),
                closing_total_p50=float(total_p50),
                closing_total_p95=float(total_p95),
                closing_total_mean=float(np.mean(totals[period_index])),
                closing_total_std=float(np.std(totals[period_index])),
                by_level_p5=by_level_p5,
                by_level_p50=by_level_p50,
                by_level_p95=by_level_p95,
            )
        )

    result = SimulationResult(
        n_sims=n_sims,
        seed=seed,
        n_periods=n_periods,
        periods=periods,
        deterministic_closing_by_level=deterministic_by_level,
        deterministic_closing_total=deterministic_total,
    )
    raw_totals = [[float(value) for value in row] for row in totals]
    result._closing_totals = raw_totals
    result._closing_totals_by_period = raw_totals
    return result


def sensitivity_analysis(
    opening: dict[str, float],
    base: PeriodAssumptions,
    config: SimulationConfig,
    param_names: tuple[str, ...] = ("voluntary_turnover_rate", "retirement_rate"),
    cancel_event: Optional[threading.Event] = None,
) -> dict[str, float]:
    """One-at-a-time (OAT) local sensitivity of final closing total.

    For each parameter in ``param_names`` (exit-rate fields of
    ``PeriodAssumptions``), the parameter is increased by 20% relative to
    its base value (clipped to 1.0), the simulation is re-run with the
    *same* seed/config, and the change in mean final-period closing total
    versus the base run is returned: ``{param_name: delta}``. A turnover
    increase should give a negative delta. Only one parameter moves at a
    time, so this is a local, ceteris-paribus sensitivity -- it says
    nothing about interactions between parameters.
    """
    if isinstance(param_names, str) or param_names is None:
        raise ValueError(
            f"param_names must be a tuple/list of parameter names, got {param_names!r}."
        )
    param_list = list(param_names)
    for param_name in param_list:
        if param_name not in _ALLOWED_SENSITIVITY_PARAMS:
            raise ValueError(
                f"Unsupported sensitivity parameter {param_name!r}; expected one of "
                f"{_ALLOWED_SENSITIVITY_PARAMS!r}."
            )
    # Capture base values before any simulation runs.
    original_values: dict[str, float] = {}
    for param_name in param_list:
        try:
            raw = getattr(base, param_name)
        except AttributeError as exc:
            raise ValueError(
                f"base must be a PeriodAssumptions with a {param_name!r} attribute."
            ) from exc
        original_values[param_name] = _finite_real(raw, f"base.{param_name}")

    baseline = simulate_workforce(opening, base, config, cancel_event=cancel_event)
    if not baseline.periods:
        raise ValueError("config.n_periods must be >= 1 for sensitivity analysis.")
    baseline_mean_final = baseline.periods[-1].closing_total_mean

    deltas: dict[str, float] = {}
    for param_name in param_list:
        perturbed_value = min(1.0, original_values[param_name] * 1.20)
        perturbed_base = _clone_with_rate(base, param_name, perturbed_value)
        perturbed = simulate_workforce(
            opening, perturbed_base, config, cancel_event=cancel_event
        )
        deltas[param_name] = float(
            perturbed.periods[-1].closing_total_mean - baseline_mean_final
        )
    return deltas


def sensitivity_ranking(
    opening: dict[str, float],
    base: PeriodAssumptions,
    config: SimulationConfig,
    params: tuple[str, ...] = (
        "voluntary_turnover_rate",
        "involuntary_turnover_rate",
        "retirement_rate",
    ),
    cancel_event: Optional[threading.Event] = None,
    param_names: Optional[tuple[str, ...]] = None,
) -> list[dict]:
    """Ranked one-at-a-time sensitivity of mean final closing total.

    Reuses :func:`sensitivity_analysis` (each parameter increased by
    20%, re-run with the same seed/config as the baseline, delta of
    mean final-period closing total) and returns
    ``[{"param": name, "delta_mean_final": delta}, ...]`` sorted by
    ``abs(delta_mean_final)`` descending, so the parameter that moves
    the final workforce most per +20% comes first. Ties keep the
    caller's ``params`` order (stable sort). ``param_names`` is
    accepted as an alias keyword for ``params`` (matching
    :func:`sensitivity_analysis`) and takes precedence when given.
    Turnover-rate increases should give negative deltas.
    """
    effective_params = param_names if param_names is not None else params
    # sensitivity_analysis validates param_names (raising ValueError
    # for a bare string / unknown parameter) before simulating.
    deltas = sensitivity_analysis(
        opening,
        base,
        config,
        param_names=effective_params,  # type: ignore[arg-type]
        cancel_event=cancel_event,
    )
    ranking = [
        {"param": param_name, "delta_mean_final": float(delta)}
        for param_name, delta in deltas.items()
    ]
    ranking.sort(key=lambda item: abs(item["delta_mean_final"]), reverse=True)
    return ranking
