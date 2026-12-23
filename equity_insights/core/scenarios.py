"""Scenario builder.

``build_scenario`` returns a list of :class:`PeriodAssumptions` for a named
scenario, ready to feed to :func:`equity_insights.core.workforce.forecast_workforce`.

Named scenarios:
- ``"baseline"``: base recruitment and base rates unchanged.
- ``"hiring_freeze"``: recruitment is 0 at every level.
- ``"accelerated_growth"``: recruitment multiplied by 1.5.
- ``"contraction"``: recruitment multiplied by 0.5, involuntary rate x2.
- ``"increased_turnover"``: voluntary rate x1.8, capped at 0.9.
- ``"reduced_turnover"``: voluntary rate x0.5.
- ``"retirement_wave"``: retirement rate x3 for the first 3 periods, then x1.5.
- ``"promotion_expansion"``: each period, 5% of each level (post-exit pool,
  based on the opening level counted for the current simulated period) is
  promoted to the next higher level, clipped so outflow never exceeds the
  post-exit pool. The highest level has no higher level to promote into.
  "Next level" is the next higher occupational level, i.e. the chain runs
  Unskilled -> Semi-skilled -> ... -> Top management (the reverse of the
  senior-to-junior OCCUPATIONAL_LEVELS listing) for canonical levels
  present, followed by any other levels in opening/recruitment order.
- ``"custom"``: uses ``overrides`` (see below).

Rates are always clipped to ``[0, 1]`` (negative inputs therefore become 0).
If the three clipped exit rates sum to more than 1 they are scaled down
proportionally (each multiplied by ``1 / sum``) so the total is exactly 1;
that scaling is the documented guard against an invalid rate triple.

``custom`` overrides (also honoured, where sensible, by other scenarios):
- ``voluntary_turnover_rate`` / ``voluntary`` / ``base_voluntary``,
  ``involuntary_turnover_rate`` / ``involuntary`` / ``base_involuntary``,
  ``retirement_rate`` / ``retirement`` / ``base_retirement``: a scalar rate
  for every period, or a sequence of per-period rates.
- ``recruitment_by_level`` / ``recruitment`` / ``base_recruitment_by_level``:
  a dict applied every period, or a sequence of per-period dicts.
- ``promotions`` / ``promotion``: a dict applied every period, or a
  sequence of per-period dicts.
- ``periods`` / ``period_assumptions`` / ``assumptions_by_period``: a full
  sequence of ``PeriodAssumptions`` (or equivalent dicts) of length
  ``n_periods`` (custom only; rates are clipped/scaled as above).

Unknown scenario names and, for ``"custom"``, unrecognised override keys
raise ``ValueError``. Negative or non-finite recruitment/opening counts and
bad ``n_periods`` raise ``ValueError``.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

from .workforce import PeriodAssumptions

__all__ = ["build_scenario", "SCENARIO_NAMES"]


SCENARIO_NAMES: list[str] = [
    "baseline",
    "hiring_freeze",
    "accelerated_growth",
    "contraction",
    "increased_turnover",
    "reduced_turnover",
    "retirement_wave",
    "promotion_expansion",
    "custom",
]

# Canonical occupational levels, senior -> junior as listed in
# equity_insights.synthetic.OCCUPATIONAL_LEVELS. promotion_expansion promotes
# each level to the next *higher* level, so it traverses this list in
# reverse (Unskilled -> ... -> Top management).
_PROMOTION_ORDER = [
    "Top management",
    "Senior management",
    "Professionally qualified",
    "Skilled technical",
    "Semi-skilled",
    "Unskilled",
]

_RATE_ALIASES = {
    "voluntary": ("voluntary_turnover_rate", "voluntary", "base_voluntary"),
    "involuntary": ("involuntary_turnover_rate", "involuntary", "base_involuntary"),
    "retirement": ("retirement_rate", "retirement", "base_retirement"),
}
_RECRUITMENT_ALIASES = ("recruitment_by_level", "recruitment", "base_recruitment_by_level")
_PROMOTION_ALIASES = ("promotions", "promotion")
_PERIODS_ALIASES = ("periods", "period_assumptions", "assumptions_by_period")
_KNOWN_OVERRIDE_KEYS = set(_RECRUITMENT_ALIASES) | set(_PROMOTION_ALIASES) | set(_PERIODS_ALIASES)
for _aliases in _RATE_ALIASES.values():
    _KNOWN_OVERRIDE_KEYS.update(_aliases)


def _finite_number(value: object, name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number, got {value!r}.")
    import numbers

    if not isinstance(value, numbers.Real):
        raise ValueError(f"{name} must be a number, got {value!r}.")
    result = float(value)  # type: ignore[arg-type]
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite, got {result!r}.")
    return result


def _count_dict(value: object, name: str) -> dict[str, float]:
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a dict mapping level names to counts, got {value!r}.")
    out: dict[str, float] = {}
    for level, count in value.items():
        if not isinstance(level, str) or level == "":
            raise ValueError(f"{name} level names must be non-empty strings, got {level!r}.")
        numeric = _finite_number(count, f"{name}[{level!r}]")
        if numeric < 0.0:
            raise ValueError(f"{name}[{level!r}] must not be negative, got {numeric!r}.")
        out[level] = numeric
    return out


def _promotion_dict(value: object, name: str) -> dict[tuple[str, str], float]:
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a dict mapping (from_level, to_level) tuples to counts, got {value!r}.")
    out: dict[tuple[str, str], float] = {}
    for key, amount_raw in value.items():
        if not isinstance(key, tuple) or len(key) != 2:
            raise ValueError(f"{name} keys must be (from_level, to_level) tuples, got {key!r}.")
        src, dst = key
        if not isinstance(src, str) or src == "" or not isinstance(dst, str) or dst == "":
            raise ValueError(f"{name} level names must be non-empty strings, got {key!r}.")
        if src == dst:
            raise ValueError(f"{name}: promotion from {src!r} to itself is not allowed.")
        amount = _finite_number(amount_raw, f"{name}[{key!r}]")
        if amount < 0.0:
            raise ValueError(f"{name}[{key!r}] must not be negative, got {amount!r}.")
        out[(src, dst)] = amount
    return out


def _clip_rates(voluntary: float, involuntary: float, retirement: float) -> tuple[float, float, float]:
    """Clip each rate to [0, 1]; if the sum exceeds 1, scale down proportionally."""
    v = min(max(voluntary, 0.0), 1.0)
    i = min(max(involuntary, 0.0), 1.0)
    r = min(max(retirement, 0.0), 1.0)
    total = v + i + r
    if total > 1.0:
        scale = 1.0 / total
        v, i, r = v * scale, i * scale, r * scale
    return v, i, r


def _pick_override(overrides: dict, aliases: tuple[str, ...]) -> object:
    for key in aliases:
        if key in overrides:
            return overrides[key]
    return None


def _has_override(overrides: dict, aliases: tuple[str, ...]) -> bool:
    return any(key in overrides for key in aliases)


def _resolve_rate(value: object, period_index: int, name: str) -> float:
    """Scalar used every period, or a sequence indexed by period."""
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        if period_index >= len(value):
            raise ValueError(f"{name} sequence has {len(value)} entries but period {period_index} was requested.")
        return _finite_number(value[period_index], f"{name}[{period_index}]")
    return _finite_number(value, name)


def _resolve_dict(value: object, period_index: int, name: str, kind: str) -> dict:
    """Dict used every period, or a sequence of per-period dicts."""
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        if period_index >= len(value):
            raise ValueError(f"{name} sequence has {len(value)} entries but period {period_index} was requested.")
        value = value[period_index]
    if kind == "recruitment":
        return _count_dict(value, f"{name}[{period_index}]" if isinstance(value, dict) else name)  # type: ignore[return-value]
    return _promotion_dict(value, name)  # type: ignore[return-value]


def _coerce_period_assumptions(item: object, index: int) -> PeriodAssumptions:
    prefix = f"periods[{index}]"
    if isinstance(item, PeriodAssumptions):
        voluntary = _finite_number(item.voluntary_turnover_rate, f"{prefix}.voluntary_turnover_rate")
        involuntary = _finite_number(item.involuntary_turnover_rate, f"{prefix}.involuntary_turnover_rate")
        retirement = _finite_number(item.retirement_rate, f"{prefix}.retirement_rate")
        recruitment = _count_dict(item.recruitment_by_level, f"{prefix}.recruitment_by_level")
        promotions = _promotion_dict(item.promotions, f"{prefix}.promotions")
    elif isinstance(item, Mapping):
        mapping = dict(item)
        voluntary = _finite_number(mapping.get("voluntary_turnover_rate", 0.0), f"{prefix}.voluntary_turnover_rate")
        involuntary = _finite_number(mapping.get("involuntary_turnover_rate", 0.0), f"{prefix}.involuntary_turnover_rate")
        retirement = _finite_number(mapping.get("retirement_rate", 0.0), f"{prefix}.retirement_rate")
        recruitment = _count_dict(mapping.get("recruitment_by_level", {}), f"{prefix}.recruitment_by_level")
        promotions = _promotion_dict(mapping.get("promotions", {}), f"{prefix}.promotions")
    else:
        raise ValueError(f"{prefix} must be a PeriodAssumptions or a dict, got {item!r}.")
    v, i, r = _clip_rates(voluntary, involuntary, retirement)
    return PeriodAssumptions(
        voluntary_turnover_rate=v,
        involuntary_turnover_rate=i,
        retirement_rate=r,
        recruitment_by_level=dict(recruitment),
        promotions=dict(promotions),
    )


def build_scenario(
    name: str,
    opening: dict,
    base_recruitment_by_level: dict,
    base_voluntary: float = 0.10,
    base_involuntary: float = 0.02,
    base_retirement: float = 0.01,
    n_periods: int = 12,
    **overrides,
) -> list[PeriodAssumptions]:
    """Build ``n_periods`` period assumptions for the named scenario.

    See the module docstring for scenario definitions, override keys and
    the rate clipping/scaling guard. Raises ``ValueError`` for an unknown
    scenario name or invalid inputs.
    """
    if name not in SCENARIO_NAMES:
        raise ValueError(
            f"Unknown scenario {name!r}. Valid scenarios are: {', '.join(SCENARIO_NAMES)}."
        )
    if isinstance(n_periods, bool):
        raise ValueError(f"n_periods must be a non-negative integer, got {n_periods!r}.")
    try:
        import operator

        n = operator.index(n_periods)
    except TypeError as exc:
        raise ValueError(f"n_periods must be a non-negative integer, got {n_periods!r}.") from exc
    if n < 0:
        raise ValueError(f"n_periods must not be negative, got {n!r}.")

    # Tolerate nested override dicts: build_scenario("custom", ...,
    # overrides={...}) or rates={...} are unwrapped one level; explicit
    # keyword overrides win over nested ones.
    _nested: dict = {}
    for _special in ("overrides", "custom_overrides", "assumptions", "rates", "turnover_rates"):
        if _special in overrides:
            _value = overrides.pop(_special)
            if not isinstance(_value, dict):
                raise ValueError(f"Override {_special!r} must be a dict, got {_value!r}.")
            _nested.update(_value)
    if _nested:
        overrides = {**_nested, **overrides}

    opening_counts = _count_dict(opening, "opening")
    base_recruitment = _count_dict(base_recruitment_by_level, "base_recruitment_by_level")
    base_voluntary_f = _finite_number(base_voluntary, "base_voluntary")
    base_involuntary_f = _finite_number(base_involuntary, "base_involuntary")
    base_retirement_f = _finite_number(base_retirement, "base_retirement")

    if name == "custom":
        unknown = sorted(set(overrides) - _KNOWN_OVERRIDE_KEYS)
        if unknown:
            raise ValueError(
                f"Unknown custom override(s): {', '.join(unknown)}. "
                f"Recognised overrides are: {', '.join(sorted(_KNOWN_OVERRIDE_KEYS))}."
            )
        if _has_override(overrides, _PERIODS_ALIASES):
            supplied = _pick_override(overrides, _PERIODS_ALIASES)
            if not isinstance(supplied, Sequence) or isinstance(supplied, (str, bytes)):
                raise ValueError("Custom 'periods' override must be a sequence of PeriodAssumptions.")
            if len(supplied) != n:
                raise ValueError(
                    f"Custom 'periods' override has {len(supplied)} entries but n_periods is {n}."
                )
            return [_coerce_period_assumptions(item, idx) for idx, item in enumerate(supplied)]

    # Effective base rates: scalar overrides (or per-period sequences) win
    # over the base_* parameters, for every scenario.
    def _base_rate(kind: str, default: float, period_index: int) -> float:
        aliases = _RATE_ALIASES[kind]
        if _has_override(overrides, aliases):
            return _resolve_rate(_pick_override(overrides, aliases), period_index, aliases[0])
        return default

    recruitment_override = _pick_override(overrides, _RECRUITMENT_ALIASES) if _has_override(overrides, _RECRUITMENT_ALIASES) else None
    promotions_override = _pick_override(overrides, _PROMOTION_ALIASES) if _has_override(overrides, _PROMOTION_ALIASES) else None

    def _recruitment_for(period_index: int) -> dict[str, float]:
        if name == "custom" and recruitment_override is not None:
            return dict(_resolve_dict(recruitment_override, period_index, "recruitment_by_level", "recruitment"))
        if name == "hiring_freeze":
            return {level: 0.0 for level in base_recruitment}
        if name == "accelerated_growth":
            return {level: count * 1.5 for level, count in base_recruitment.items()}
        if name == "contraction":
            return {level: count * 0.5 for level, count in base_recruitment.items()}
        return dict(base_recruitment)

    def _promotions_override_for(period_index: int) -> dict[tuple[str, str], float]:
        if promotions_override is None:
            return {}
        return dict(_resolve_dict(promotions_override, period_index, "promotions", "promotions"))

    periods: list[PeriodAssumptions] = []

    if name == "promotion_expansion":
        # Promotion chain: canonical levels from junior to senior (next
        # higher level), then any remaining levels in
        # opening/recruitment insertion order.
        present: list[str] = []
        for level in reversed(_PROMOTION_ORDER):
            if level in opening_counts or level in base_recruitment:
                present.append(level)
        for level in list(opening_counts) + list(base_recruitment):
            if level not in present:
                present.append(level)

        # Simulate period-by-period so the 5% shift is taken from each
        # period's actual post-exit pool and is clipped to that pool.
        current: dict[str, float] = dict(opening_counts)
        for level in base_recruitment:
            current.setdefault(level, 0.0)

        for period_index in range(n):
            vb = _base_rate("voluntary", base_voluntary_f, period_index)
            ib = _base_rate("involuntary", base_involuntary_f, period_index)
            rb = _base_rate("retirement", base_retirement_f, period_index)
            v, i, r = _clip_rates(vb, ib, rb)
            exit_rate = v + i + r
            recruitment = _recruitment_for(period_index)

            promotions: dict[tuple[str, str], float] = {}
            promotion_out: dict[str, float] = {level: 0.0 for level in present}
            for position in range(len(present) - 1):
                src = present[position]
                dst = present[position + 1]
                available = current.get(src, 0.0) * (1.0 - exit_rate)
                if available < 0.0:
                    available = 0.0
                amount = min(0.05 * current.get(src, 0.0), available)
                if amount > 0.0:
                    promotions[(src, dst)] = amount
                    promotion_out[src] = promotion_out.get(src, 0.0) + amount
            if promotions_override is not None:
                promotions = _promotions_override_for(period_index)
                promotion_out = {}
                for (src, _dst), amount in promotions.items():
                    promotion_out[src] = promotion_out.get(src, 0.0) + amount

            periods.append(
                PeriodAssumptions(
                    voluntary_turnover_rate=v,
                    involuntary_turnover_rate=i,
                    retirement_rate=r,
                    recruitment_by_level=dict(recruitment),
                    promotions=dict(promotions),
                )
            )

            # Advance the simulated pool: post-exit - out + in + recruitment.
            promotion_in: dict[str, float] = {}
            for (_src, dst), amount in promotions.items():
                promotion_in[dst] = promotion_in.get(dst, 0.0) + amount
            next_current: dict[str, float] = {}
            all_levels = list(dict.fromkeys(list(current) + list(recruitment) + [s for s, _d in promotions] + [d for _s, d in promotions]))
            for level in all_levels:
                post = current.get(level, 0.0) * (1.0 - exit_rate)
                if post < 0.0 and post >= -(1e-9 * max(1.0, current.get(level, 0.0))):
                    post = 0.0
                closing = post - promotion_out.get(level, 0.0) + promotion_in.get(level, 0.0) + recruitment.get(level, 0.0)
                next_current[level] = closing
            current = next_current
        return periods

    for period_index in range(n):
        voluntary_base = _base_rate("voluntary", base_voluntary_f, period_index)
        involuntary_base = _base_rate("involuntary", base_involuntary_f, period_index)
        retirement_base = _base_rate("retirement", base_retirement_f, period_index)

        voluntary = voluntary_base
        involuntary = involuntary_base
        retirement = retirement_base

        if name == "contraction":
            involuntary = involuntary_base * 2.0
        elif name == "increased_turnover":
            voluntary = min(voluntary_base * 1.8, 0.9)
        elif name == "reduced_turnover":
            voluntary = voluntary_base * 0.5
        elif name == "retirement_wave":
            retirement = retirement_base * (3.0 if period_index < 3 else 1.5)

        v, i, r = _clip_rates(voluntary, involuntary, retirement)
        periods.append(
            PeriodAssumptions(
                voluntary_turnover_rate=v,
                involuntary_turnover_rate=i,
                retirement_rate=r,
                recruitment_by_level=_recruitment_for(period_index),
                promotions=_promotions_override_for(period_index),
            )
        )

    return periods
