"""Correlated (common-factor) economic shocks for Monte Carlo simulation.

Method
------
A *common* shock ``z_t`` is drawn per period with AR(1) persistence::

    z_0 = e_0
    z_t = phi * z_{t-1} + sqrt(1 - phi**2) * e_t,      e_t ~ N(0, 1)

so ``z_t`` is stationary with mean 0 and variance 1 for every
``phi`` in ``[0, 0.95]`` (``phi=0`` is white noise).  Each level ``L``
also gets an idiosyncratic ``e_{t,L} ~ N(0, 1)``, independent across
levels and periods.  The effective (combined) shock for a level is a
shared/idiosyncratic mixture with cross-level correlation ``rho``::

    s_{t,L} = sqrt(rho) * z_t + sqrt(1 - rho) * e_{t,L}

``s`` has variance 1, and two distinct levels in the same period have
correlation ``rho``.  At ``rho=1`` every level's path is exactly the
common path (the idiosyncratic term has weight 0); at ``rho=0`` the
levels are independent.  Note the lag-1 autocorrelation of a level
path is ``rho * phi``: persistence enters only through the common
component, so ``rho=0`` paths are serially uncorrelated even when
``phi > 0``.

When used by :func:`equity_insights.stats.montecarlo.simulate_workforce`
the same ``s_{t,L}`` drives all shock channels for that level/period,
with the sign convention that a *positive* shock is a high-churn /
high-activity period:

* **Turnover:** the exit-rate centre is shifted additively by
  ``turnover_shock_sd * s`` before the existing Gaussian perturbation
  (``clip(N(centre, turnover_sd), 0, 1)``) or, with no Gaussian
  perturbation, before clipping the centre itself to ``[0, 1]`` -- the
  existing clip/rescale guards then apply unchanged.
* **Retirement:** the retirement component is shifted additively,
  ``clip(base_retirement + retirement_shock_sd * s, 0, 1)``, and that
  adjusted component (instead of the base rate) enters the exit
  centre.  Only the total exit rate drives headcount (as in the
  existing engine), so this is an additive retirement contribution to
  the total, floored at 0 component-wise.
* **Recruitment:** planned hires are multiplied by
  ``exp(recruitment_shock_sd_fraction * s)``, clipped to ``[0, 3]``
  (the exponential is already positive, so the floor 0 is never
  attained for finite exponents; the cap 3 binds in the right tail).
  The multiplier is applied to the base hire *before* the Gaussian /
  Poisson / negative-binomial hire draw, so every recruitment
  distribution sees the shocked mean.  A planned hire of exactly 0
  stays 0 (``0 * multiplier == 0``, and no draw is made).

Expansion/contraction uncertainty is the *combination* of the
recruitment multiplier and the turnover/retirement shifts acting in
the same period; there is no separate expansion shock.  Promotions
are not shocked.

``duration_periods`` limits the shock to the first ``k`` periods: in
the returned ``by_level`` paths every entry at ``t >= k`` is exactly
0.0.  The returned ``common`` path is always the raw (full-length)
AR(1) series, before duration masking.

RNG-stream contract
-------------------
:func:`draw_shock_path` consumes, in order, ``n_periods`` innovations
for the common path followed by ``n_periods`` idiosyncratic draws per
level (in the caller's level order), regardless of ``rho``,
``duration_periods``, the ``enabled`` flag, or the SD values -- the
number of draws is a function of ``n_periods`` and the level count
only.  In ``simulate_workforce`` the path for a simulation is drawn
from the simulation's single ``default_rng(seed)`` stream *before*
that simulation's period loop (only when shocks are enabled with at
least one positive SD), so with shocks disabled -- ``shock=None``,
``enabled=False``, or enabled with all SDs 0 -- exactly zero extra
draws are consumed and seeded results are bit-identical to the
pre-shock engine.

``seed_offset``: by default (0) shock paths are drawn from the main
simulation stream as described above.  A non-zero ``seed_offset``
instead draws all shock paths from a dedicated stream seeded
``seed + seed_offset`` (leaving the main stream untouched), which
decorrelates the shock path from the idiosyncratic draws.  In
:func:`draw_shock_path` standalone use, ``seed_offset`` is only
applied when ``rng`` is given as an integer seed (see below).

Limitations
-----------
* Gaussian factors are unbounded; clipping of rates to ``[0, 1]`` and
  of the recruitment multiplier to ``[0, 3]`` piles mass at the bounds
  and makes shocked means asymmetric (e.g. a symmetric turnover shock
  on a small base rate raises the mean exit rate, and a symmetric
  recruitment shock raises mean hires because ``E[exp(sd*s)] > 1``).
* One factor ``s`` per level/period drives turnover, retirement and
  recruitment together (perfectly correlated channel signs, different
  SD scalings): there are no independent turnover-only and
  hiring-only common shocks, and no promotion shock.
* ``phi`` and ``rho`` are constant over the whole path; idiosyncratic
  shocks have no persistence of their own.

Validation follows the package convention
(:func:`equity_insights.core.transitions.validate_transition_matrix`):
:func:`validate_shock_config` *returns* a list of error strings
(empty when valid) instead of raising, so callers can surface every
problem at once.  :func:`draw_shock_path` and ``simulate_workforce``
are stricter and raise ``ValueError`` on an invalid config, because
silently simulating with one would misstate the uncertainty.
"""

from __future__ import annotations

import dataclasses
import math
import numbers

import numpy as np

__all__ = [
    "ShockConfig",
    "validate_shock_config",
    "draw_shock_path",
]

_SD_FIELDS = (
    "turnover_shock_sd",
    "recruitment_shock_sd_fraction",
    "retirement_shock_sd",
)


@dataclasses.dataclass
class ShockConfig:
    """Configuration for correlated shocks in ``simulate_workforce``.

    ``enabled=False`` (the default) means no shock draws are made and
    results are identical to a run with ``shock=None``.
    ``persistence`` is the AR(1) coefficient ``phi`` of the common
    factor; ``cross_level_correlation`` is ``rho``;
    ``duration_periods=None`` means the shock is active for all
    simulated periods.  See the module docstring for the full model
    and the meaning of ``seed_offset``.
    """

    enabled: bool = False
    turnover_shock_sd: float = 0.0
    recruitment_shock_sd_fraction: float = 0.0
    retirement_shock_sd: float = 0.0
    persistence: float = 0.0
    duration_periods: int | None = None
    cross_level_correlation: float = 0.0
    seed_offset: int = 0


def _is_real(value: object) -> bool:
    return not isinstance(value, bool) and isinstance(value, numbers.Real)


def _is_int(value: object) -> bool:
    return not isinstance(value, bool) and isinstance(value, numbers.Integral)


def validate_shock_config(config: object) -> list[str]:
    """Validate a :class:`ShockConfig`, returning a list of error strings.

    An empty list means valid.  Checks, collecting every error found:

    * ``enabled`` is a bool;
    * each SD (``turnover_shock_sd``, ``recruitment_shock_sd_fraction``,
      ``retirement_shock_sd``) is a finite real number ``>= 0``;
    * ``persistence`` (AR(1) ``phi``) is finite and in ``[0, 0.95]``;
    * ``cross_level_correlation`` (``rho``) is finite and in ``[0, 1]``;
    * ``duration_periods`` is ``None`` or an integer ``>= 1``;
    * ``seed_offset`` is an integer.

    A duck-typed config object carrying these attributes is accepted
    (missing attributes take the :class:`ShockConfig` defaults);
    ``None`` and non-config objects are reported as errors.  Malformed
    input is reported in the returned list, never raised.
    """
    errors: list[str] = []
    if config is None:
        return ["shock config must be a ShockConfig, got None."]
    if not isinstance(config, ShockConfig) and not hasattr(config, "__dict__"):
        return [f"shock config must be a ShockConfig, got {config!r}."]

    enabled = getattr(config, "enabled", False)
    if not isinstance(enabled, bool):
        errors.append(f"enabled must be a bool, got {enabled!r}.")

    for field in _SD_FIELDS:
        value = getattr(config, field, 0.0)
        if not _is_real(value):
            errors.append(f"{field} must be a real number, got {value!r}.")
        elif not math.isfinite(float(value)):
            errors.append(f"{field} must be finite, got {value!r}.")
        elif float(value) < 0.0:
            errors.append(f"{field} must be >= 0, got {float(value)!r}.")

    persistence = getattr(config, "persistence", 0.0)
    if not _is_real(persistence):
        errors.append(f"persistence must be a real number, got {persistence!r}.")
    elif not math.isfinite(float(persistence)):
        errors.append(f"persistence must be finite, got {persistence!r}.")
    elif not 0.0 <= float(persistence) <= 0.95:
        errors.append(
            f"persistence must be within [0, 0.95], got {float(persistence)!r}."
        )

    rho = getattr(config, "cross_level_correlation", 0.0)
    if not _is_real(rho):
        errors.append(f"cross_level_correlation must be a real number, got {rho!r}.")
    elif not math.isfinite(float(rho)):
        errors.append(f"cross_level_correlation must be finite, got {rho!r}.")
    elif not 0.0 <= float(rho) <= 1.0:
        errors.append(
            f"cross_level_correlation must be within [0, 1], got {float(rho)!r}."
        )

    duration = getattr(config, "duration_periods", None)
    if duration is not None:
        if not _is_int(duration):
            errors.append(
                f"duration_periods must be None or an integer, got {duration!r}."
            )
        elif int(duration) < 1:
            errors.append(f"duration_periods must be >= 1, got {int(duration)!r}.")

    seed_offset = getattr(config, "seed_offset", 0)
    if not _is_int(seed_offset):
        errors.append(f"seed_offset must be an integer, got {seed_offset!r}.")

    return errors


def _normalise_levels(levels: object) -> list[str]:
    """Return ``levels`` as a validated list of level names."""
    if levels is None:
        return []
    if isinstance(levels, str):
        return [levels] if levels != "" else []
    if not isinstance(levels, (list, tuple)):
        raise ValueError(f"levels must be a list of level names, got {levels!r}.")
    result: list[str] = []
    seen: set[str] = set()
    for level in levels:
        if not isinstance(level, str) or level == "":
            raise ValueError(f"levels must be non-empty strings, got {level!r}.")
        if level in seen:
            raise ValueError(f"levels contains duplicate level {level!r}.")
        seen.add(level)
        result.append(level)
    return result


def draw_shock_path(rng, n_periods, config=None, levels=None) -> dict:
    """Draw one shock path: ``{"common": [...], "by_level": {level: [...]}}``.

    Primary signature: ``draw_shock_path(rng, n_periods, config,
    levels=...)``.  The alternative ordering
    ``draw_shock_path(rng, levels, n_periods, config)`` is also
    accepted (detected by argument types).

    ``rng`` is normally a ``numpy.random.Generator`` (as used by
    ``simulate_workforce``); an integer seed is also accepted, in
    which case a fresh ``default_rng(seed + config.seed_offset)`` is
    constructed.  ``config=None`` means the default (zero) config.
    This function always draws the path described by ``config`` --
    the ``enabled`` flag is *not* consulted here (it is the caller's
    gate for whether to call at all, which is what keeps the
    disabled-shock RNG stream untouched in ``simulate_workforce``).
    ``levels=None`` draws only the common path (``by_level`` empty).

    Returns the raw stationary AR(1) ``common`` series and, per
    level, the combined shocks ``s_{t,L}`` with entries at
    ``t >= duration_periods`` zeroed when a duration is set.  Raises
    ``ValueError`` for an invalid config, ``n_periods`` or levels.
    """
    # -- argument-order compatibility shim ----------------------------------
    # draw_shock_path(rng, levels, n_periods, config)
    if (
        isinstance(n_periods, (list, tuple))
        and _is_int(config)
        and levels is not None
    ):
        config, n_periods, levels = levels, config, n_periods
    # draw_shock_path(rng, n_periods, levels, config)
    elif isinstance(config, (list, tuple)) and levels is not None and _is_int(n_periods):
        config, levels = levels, config

    if config is None:
        config = ShockConfig()
    errors = validate_shock_config(config)
    if errors:
        raise ValueError(f"invalid shock config: {errors!r}.")

    if not _is_int(n_periods):
        raise ValueError(f"n_periods must be an integer, got {n_periods!r}.")
    n_periods = int(n_periods)
    if n_periods < 0:
        raise ValueError(f"n_periods must be >= 0, got {n_periods!r}.")

    level_list = _normalise_levels(levels)

    seed_offset = int(getattr(config, "seed_offset", 0))
    if _is_int(rng):
        seed_value = int(rng) + seed_offset
        if seed_value < 0:
            raise ValueError(
                f"rng seed + seed_offset must be >= 0, got {seed_value!r}."
            )
        generator = np.random.default_rng(seed_value)
    elif hasattr(rng, "standard_normal"):
        generator = rng
    else:
        raise ValueError(
            f"rng must be a numpy Generator-like object or an integer seed, "
            f"got {rng!r}."
        )

    phi = float(getattr(config, "persistence", 0.0))
    rho = float(getattr(config, "cross_level_correlation", 0.0))
    duration = getattr(config, "duration_periods", None)
    duration = None if duration is None else int(duration)

    # -- common AR(1) path ---------------------------------------------------
    if n_periods > 0:
        innovations = np.asarray(
            generator.standard_normal(n_periods), dtype=float
        ).reshape(n_periods)
    else:
        innovations = np.empty(0, dtype=float)
    common = np.empty(n_periods, dtype=float)
    if n_periods > 0:
        common[0] = float(innovations[0])  # stationary start: Var(z_0) = 1
        innov_sd = math.sqrt(max(0.0, 1.0 - phi * phi))
        for t in range(1, n_periods):
            common[t] = phi * common[t - 1] + innov_sd * float(innovations[t])

    # -- per-level combined shocks -------------------------------------------
    sqrt_rho = math.sqrt(rho)
    sqrt_1m_rho = math.sqrt(1.0 - rho)
    by_level: dict[str, list[float]] = {}
    for level in level_list:
        if n_periods > 0:
            idiosyncratic = np.asarray(
                generator.standard_normal(n_periods), dtype=float
            ).reshape(n_periods)
        else:
            idiosyncratic = np.empty(0, dtype=float)
        combined = sqrt_rho * common + sqrt_1m_rho * idiosyncratic
        if duration is not None and duration < n_periods:
            combined[duration:] = 0.0
        by_level[level] = [float(value) for value in combined]

    return {
        "common": [float(value) for value in common],
        "by_level": by_level,
    }
