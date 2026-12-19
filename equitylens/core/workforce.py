"""Workforce forecasting engine.

Pure functions/dataclasses for projecting headcount by occupational level.

Flow order within each period (contract, do not reorder):
    1. Exits from the opening workforce, by level:
       voluntary = opening * voluntary_turnover_rate, and similarly for
       involuntary exits and retirements.
    2. Promotions out of the post-exit pool.
    3. Recruitment added.

Levels are the union of opening keys, recruitment keys and promotion
endpoints for the period (a level missing from the opening workforce has
an opening count of 0.0). Levels introduced in an earlier period persist
in later periods even when their count falls to zero.

All counts/rates are floats; employees are treated as continuous quantities
(the engine is an aggregate planning model, not a simulation of named
individuals). Validation raises ``ValueError`` with a clear message for:
negative counts, rates outside ``[0, 1]``, exit-rate sums above 1
(tolerance ``1e-9``), promotions from a level to itself, promotion outflow
exceeding the post-exit count at a level, and non-finite values.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

__all__ = [
    "PeriodAssumptions",
    "PeriodRecord",
    "ForecastResult",
    "forecast_workforce",
    "reconcile",
    "representation_shares",
]

_SUM_TOL = 1e-9
_PROMOTION_TOL = 1e-9


def _check_number(value: object, name: str) -> float:
    """Return ``value`` as a finite float, else raise ``ValueError``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        # Accept numpy-style real scalars without importing numpy: anything
        # with a __float__ that is an instance of numbers.Real.
        import numbers

        if isinstance(value, bool) or not isinstance(value, numbers.Real):
            raise ValueError(f"{name} must be a real number, got {value!r}.")
    result = float(value)  # type: ignore[arg-type]
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite, got {result!r}.")
    return result


def _check_count(value: object, name: str) -> float:
    result = _check_number(value, name)
    if result < 0.0:
        raise ValueError(f"{name} must not be negative, got {result!r}.")
    return result


def _check_rate(value: object, name: str) -> float:
    result = _check_number(value, name)
    if result < 0.0 or result > 1.0:
        raise ValueError(f"{name} must be within [0, 1], got {result!r}.")
    return result


def _check_level_key(key: object, name: str) -> str:
    if not isinstance(key, str) or key == "":
        raise ValueError(f"{name} level names must be non-empty strings, got {key!r}.")
    return key


def _check_level_counts(value: object, name: str) -> dict[str, float]:
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a dict mapping level names to counts, got {value!r}.")
    out: dict[str, float] = {}
    for level, count in value.items():
        _check_level_key(level, name)
        out[level] = _check_count(count, f"{name}[{level!r}]")
    return out


@dataclass
class PeriodAssumptions:
    """Assumptions for one forecast period."""

    voluntary_turnover_rate: float = 0.0
    involuntary_turnover_rate: float = 0.0
    retirement_rate: float = 0.0
    recruitment_by_level: dict[str, float] = field(default_factory=dict)
    promotions: dict[tuple[str, str], float] = field(default_factory=dict)


@dataclass
class PeriodRecord:
    """Realised flows and counts for one period."""

    index: int
    opening_by_level: dict[str, float]
    voluntary_exits_by_level: dict[str, float]
    involuntary_exits_by_level: dict[str, float]
    retirement_exits_by_level: dict[str, float]
    total_exits_by_level: dict[str, float]
    hires_by_level: dict[str, float]
    promotion_in_by_level: dict[str, float]
    promotion_out_by_level: dict[str, float]
    closing_by_level: dict[str, float]
    opening_total: float
    closing_total: float


@dataclass
class ForecastResult:
    """Full forecast: the initial opening workforce plus per-period records."""

    initial_opening: dict[str, float]
    records: list[PeriodRecord] = field(default_factory=list)

    @property
    def closing_by_level(self) -> dict[str, float]:
        """Final closing workforce (the initial opening if there are no periods)."""
        if self.records:
            return dict(self.records[-1].closing_by_level)
        return dict(self.initial_opening)

    @property
    def closing_total(self) -> float:
        """Total headcount in the final period (or initially, if no periods)."""
        return float(sum(self.closing_by_level.values()))


def _validate_period(period: object, index: int) -> tuple[float, float, float, dict[str, float], dict[tuple[str, str], float]]:
    prefix = f"periods[{index}]"
    if period is None:
        raise ValueError(f"{prefix} must be a PeriodAssumptions, got None.")
    try:
        voluntary_raw = period.voluntary_turnover_rate  # type: ignore[attr-defined]
        involuntary_raw = period.involuntary_turnover_rate  # type: ignore[attr-defined]
        retirement_raw = period.retirement_rate  # type: ignore[attr-defined]
        recruitment_raw = period.recruitment_by_level  # type: ignore[attr-defined]
        promotions_raw = period.promotions  # type: ignore[attr-defined]
    except AttributeError as exc:
        raise ValueError(
            f"{prefix} must be a PeriodAssumptions with voluntary_turnover_rate, "
            f"involuntary_turnover_rate, retirement_rate, recruitment_by_level "
            f"and promotions attributes."
        ) from exc

    voluntary = _check_rate(voluntary_raw, f"{prefix}.voluntary_turnover_rate")
    involuntary = _check_rate(involuntary_raw, f"{prefix}.involuntary_turnover_rate")
    retirement = _check_rate(retirement_raw, f"{prefix}.retirement_rate")
    rate_sum = voluntary + involuntary + retirement
    if rate_sum > 1.0 + _SUM_TOL:
        raise ValueError(
            f"{prefix}: sum of exit rates (voluntary {voluntary!r} + involuntary "
            f"{involuntary!r} + retirement {retirement!r} = {rate_sum!r}) exceeds 1."
        )

    recruitment = _check_level_counts(recruitment_raw, f"{prefix}.recruitment_by_level")

    if not isinstance(promotions_raw, dict):
        raise ValueError(
            f"{prefix}.promotions must be a dict mapping (from_level, to_level) "
            f"tuples to counts, got {promotions_raw!r}."
        )
    promotions: dict[tuple[str, str], float] = {}
    for key, amount_raw in promotions_raw.items():
        if not isinstance(key, tuple) or len(key) != 2:
            raise ValueError(
                f"{prefix}.promotions keys must be (from_level, to_level) tuples, got {key!r}."
            )
        src = _check_level_key(key[0], f"{prefix}.promotions")
        dst = _check_level_key(key[1], f"{prefix}.promotions")
        if src == dst:
            raise ValueError(
                f"{prefix}.promotions: promotion from {src!r} to itself is not allowed."
            )
        amount = _check_count(amount_raw, f"{prefix}.promotions[{key!r}]")
        promotions[(src, dst)] = amount

    return voluntary, involuntary, retirement, recruitment, promotions


def forecast_workforce(opening: dict[str, float], periods: list[PeriodAssumptions]) -> ForecastResult:
    """Forecast headcount by level over ``periods`` from ``opening``.

    Per period: exits are taken from the opening workforce, promotions move
    people out of the post-exit pool, then recruitment is added. An empty
    ``periods`` list is allowed and returns the initial opening as closing.
    Raises ``ValueError`` for invalid opening counts or period assumptions.
    """
    current: dict[str, float] = _check_level_counts(opening, "opening")
    _check_count(sum(current.values()), "opening total")
    initial_opening = dict(current)

    if periods is None:
        raise ValueError("periods must be a list of PeriodAssumptions, got None.")
    if not isinstance(periods, (list, tuple)):
        raise ValueError(f"periods must be a list of PeriodAssumptions, got {periods!r}.")

    records: list[PeriodRecord] = []

    for index, period in enumerate(periods):
        voluntary_rate, involuntary_rate, retirement_rate, recruitment, promotions = _validate_period(period, index)

        # Level universe for this period, in deterministic order: current
        # opening levels, then new recruitment levels, then promotion
        # endpoints (source first, then destination).
        levels: list[str] = list(current.keys())

        def _ensure(level: str) -> None:
            if level not in levels:
                levels.append(level)

        for level in recruitment:
            _ensure(level)
        for src, dst in promotions:
            _ensure(src)
            _ensure(dst)

        opening_by_level = {level: float(current.get(level, 0.0)) for level in levels}

        voluntary_exits: dict[str, float] = {}
        involuntary_exits: dict[str, float] = {}
        retirement_exits: dict[str, float] = {}
        total_exits: dict[str, float] = {}
        post_exit: dict[str, float] = {}
        for level in levels:
            count = opening_by_level[level]
            v = count * voluntary_rate
            inv = count * involuntary_rate
            ret = count * retirement_rate
            total = v + inv + ret
            voluntary_exits[level] = v
            involuntary_exits[level] = inv
            retirement_exits[level] = ret
            total_exits[level] = total
            remaining = count - total
            # The rate-sum tolerance (1e-9) can leave a tiny negative
            # remainder; clamp only that numerical dust to zero.
            if remaining < 0.0 and remaining >= -(_SUM_TOL * max(1.0, count)):
                remaining = 0.0
            post_exit[level] = remaining

        promotion_out: dict[str, float] = {level: 0.0 for level in levels}
        promotion_in: dict[str, float] = {level: 0.0 for level in levels}
        for (src, dst), amount in promotions.items():
            promotion_out[src] += amount
            promotion_in[dst] += amount

        for level in levels:
            outflow = promotion_out[level]
            if outflow > post_exit[level] + _PROMOTION_TOL * max(1.0, post_exit[level]):
                raise ValueError(
                    f"periods[{index}]: promotion outflow from level {level!r} "
                    f"({outflow!r}) exceeds the post-exit count at that level "
                    f"({post_exit[level]!r})."
                )

        hires_by_level = {level: float(recruitment.get(level, 0.0)) for level in levels}
        closing_by_level: dict[str, float] = {}
        for level in levels:
            closing = post_exit[level] - promotion_out[level] + promotion_in[level] + hires_by_level[level]
            if closing < 0.0 and closing >= -_PROMOTION_TOL * max(1.0, post_exit[level] + hires_by_level[level]):
                closing = 0.0
            closing_by_level[level] = closing

        record = PeriodRecord(
            index=index,
            opening_by_level=dict(opening_by_level),
            voluntary_exits_by_level=dict(voluntary_exits),
            involuntary_exits_by_level=dict(involuntary_exits),
            retirement_exits_by_level=dict(retirement_exits),
            total_exits_by_level=dict(total_exits),
            hires_by_level=dict(hires_by_level),
            promotion_in_by_level=dict(promotion_in),
            promotion_out_by_level=dict(promotion_out),
            closing_by_level=dict(closing_by_level),
            opening_total=float(sum(opening_by_level.values())),
            closing_total=_check_count(sum(closing_by_level.values()), f"periods[{index}] closing total"),
        )
        records.append(record)
        current = dict(closing_by_level)

    return ForecastResult(initial_opening=initial_opening, records=records)


def _close(a: float, b: float) -> bool:
    return math.isfinite(a) and math.isfinite(b) and abs(a - b) <= 1e-6 * max(1.0, abs(a), abs(b))


def reconcile(result: ForecastResult) -> bool:
    """Check forecast accounting identities (tolerance 1e-6 relative).

    For every period and level:
    ``closing = opening - total_exits - promotion_out + promotion_in + hires``,
    with total exits equal to voluntary + involuntary + retirement exits.
    Totals must satisfy ``closing_total = opening_total - total_exits + hires``
    (promotions net to zero across levels) and the recorded totals must match
    the sums of their per-level breakdowns. Periods must chain: each period's
    opening equals the previous period's closing (the initial opening for
    period 0), indices must be sequential, and no count may be negative or
    non-finite. Returns ``False`` (never raises) for a malformed result.
    """
    try:
        initial = result.initial_opening  # type: ignore[attr-defined]
        records = result.records  # type: ignore[attr-defined]
    except AttributeError:
        return False
    if not isinstance(initial, dict) or not isinstance(records, (list, tuple)):
        return False

    previous_closing: dict[str, float] = {}
    for level, value in initial.items():
        try:
            numeric = _check_count(value, f"initial_opening[{level!r}]")
        except (ValueError, TypeError, OverflowError):
            return False
        previous_closing[level] = numeric

    if not math.isfinite(sum(previous_closing.values())):
        return False
    for expected_index, record in enumerate(records):
        try:
            if type(record.index) is not int or record.index != expected_index:
                return False
            opening = record.opening_by_level
            closing = record.closing_by_level
            voluntary = record.voluntary_exits_by_level
            involuntary = record.involuntary_exits_by_level
            retirement = record.retirement_exits_by_level
            total_exits = record.total_exits_by_level
            hires = record.hires_by_level
            promo_in = record.promotion_in_by_level
            promo_out = record.promotion_out_by_level
            opening_total = _check_count(record.opening_total, "opening total")
            closing_total = _check_count(record.closing_total, "closing total")
        except (AttributeError, TypeError, ValueError, OverflowError):
            return False

        breakdowns = (opening, closing, voluntary, involuntary, retirement, total_exits, hires, promo_in, promo_out)
        if any(not isinstance(d, dict) for d in breakdowns):
            return False

        levels: set[str] = set()
        for d in breakdowns:
            levels.update(d.keys())

        # Validate before arithmetic, including chaining on a dropped level.
        levels.update(previous_closing)
        period_opening_total = 0.0
        period_closing_total = 0.0
        period_exits_total = 0.0
        period_hires_total = 0.0
        for level in levels:
            try:
                vals = {
                    "opening": _check_count(opening.get(level, 0.0), "level count"),
                    "closing": _check_count(closing.get(level, 0.0), "level count"),
                    "voluntary": _check_count(voluntary.get(level, 0.0), "level count"),
                    "involuntary": _check_count(involuntary.get(level, 0.0), "level count"),
                    "retirement": _check_count(retirement.get(level, 0.0), "level count"),
                    "total_exits": _check_count(total_exits.get(level, 0.0), "level count"),
                    "hires": _check_count(hires.get(level, 0.0), "level count"),
                    "promotion_in": _check_count(promo_in.get(level, 0.0), "level count"),
                    "promotion_out": _check_count(promo_out.get(level, 0.0), "level count"),
                }
            except (TypeError, ValueError, OverflowError):
                return False
            if not _close(vals["opening"], previous_closing.get(level, 0.0)):
                return False
            available = vals["opening"] - vals["total_exits"]
            if available < -_SUM_TOL * max(1.0, vals["opening"]):
                return False
            if vals["promotion_out"] > max(0.0, available) + _PROMOTION_TOL * max(1.0, available):
                return False
            if not _close(vals["total_exits"], vals["voluntary"] + vals["involuntary"] + vals["retirement"]):
                return False
            expected_closing = (
                vals["opening"]
                - vals["total_exits"]
                - vals["promotion_out"]
                + vals["promotion_in"]
                + vals["hires"]
            )
            if not _close(vals["closing"], expected_closing):
                return False
            period_opening_total += vals["opening"]
            period_closing_total += vals["closing"]
            period_exits_total += vals["total_exits"]
            period_hires_total += vals["hires"]

        if not (_close(opening_total, period_opening_total) and _close(closing_total, period_closing_total)):
            return False
        # Total identity: promotions net to zero across levels.
        if not _close(period_closing_total, period_opening_total - period_exits_total + period_hires_total):
            return False

        previous_closing = closing

    return True


def representation_shares(by_level: dict[str, float]) -> dict[str, float]:
    """Share of total headcount per level.

    A zero total yields 0.0 for every level. Negative or non-finite counts
    raise ``ValueError``.
    """
    counts = _check_level_counts(by_level, "by_level")
    scale = max(counts.values(), default=0.0)
    if scale == 0.0:
        return {level: 0.0 for level in counts}
    total = math.fsum(count / scale for count in counts.values())
    return {level: (count / scale) / total for level, count in counts.items()}
