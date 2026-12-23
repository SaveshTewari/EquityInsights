"""Workforce transition matrices (aggregate, expectation semantics).

A transition matrix maps each from-state (occupational level) to a
distribution over to-states, plus a terminal ``EXIT`` state for people
who leave the workforce.  Rows are sparse: a target omitted from a row
has probability 0 from that row.

:func:`apply_transitions` is a *linear expectation* operator, not a
simulation of named individuals.  Fractional counts are allowed and
preserved: ``out[to] += counts[from] * p(from -> to)``.  Read the
outputs as expected headcounts (the same continuous/aggregate stance
as :mod:`equity_insights.core.workforce`), not as integer people.  Mass
moving to ``EXIT`` leaves the workforce states but is returned under
the ``EXIT_STATE`` key, so the including-EXIT total is conserved:
``sum(apply_transitions(counts, m).values()) == sum(counts.values())``
(up to floating-point rounding, checked within ``1e-9`` relative by
:func:`check_conservation`).

Limitations: a single period-independent matrix describes every step
applied with it (the caller applies it repeatedly if desired); there
is no sampling variability, no correlation between movers, and no
heterogeneity within a level.  Validation follows the package
convention (:func:`equity_insights.regulatory.validate.validate_package`):
:func:`validate_transition_matrix` *returns* a list of error strings
(empty when valid) instead of raising, so callers can surface every
problem at once.  :func:`apply_transitions` is stricter and raises
``ValueError`` on an invalid matrix, because silently applying a
non-stochastic matrix would break conservation.
"""

from __future__ import annotations

import math
import numbers
from collections.abc import Mapping

__all__ = [
    "EXIT_STATE",
    "validate_transition_matrix",
    "apply_transitions",
    "check_conservation",
]

EXIT_STATE = "EXIT"

_ROW_SUM_TOL = 1e-6
_CONSERVATION_TOL = 1e-9


def _is_real(value: object) -> bool:
    return not isinstance(value, bool) and isinstance(value, numbers.Real)


def validate_transition_matrix(
    matrix: dict[str, dict[str, float]], states: list[str]
) -> list[str]:
    """Validate a transition matrix, returning a list of error strings.

    An empty list means valid.  Checks, collecting every error found:

    * ``states`` is a non-empty list of distinct non-empty strings and
      does not contain ``EXIT_STATE`` (reserved for the terminal state);
    * ``matrix`` is a non-empty dict whose keys are exactly ``states``
      (every from-state present, no unknown from-states);
    * every row is a dict whose targets are a subset of
      ``states + [EXIT_STATE]``;
    * every probability is a finite real number in ``[0, 1]``
      (negative probabilities are reported as such);
    * every row sums to 1.0 within ``1e-6`` (omitted targets count as 0).

    Malformed input is reported in the returned list, never raised,
    matching ``validate_package`` in the regulatory package.
    """
    errors: list[str] = []

    # --- states ------------------------------------------------------------
    state_list: list[str] = []
    if isinstance(states, (str, bytes)) or not isinstance(states, (list, tuple)):
        errors.append(f"states must be a list of level names, got {states!r}.")
        states_ok = False
    else:
        states_ok = True
        if len(states) == 0:
            errors.append("states must be non-empty.")
            states_ok = False
        seen: set[str] = set()
        for state in states:
            if not isinstance(state, str) or state == "":
                errors.append(
                    f"states entries must be non-empty strings, got {state!r}."
                )
                states_ok = False
                continue
            if state == EXIT_STATE:
                errors.append(
                    f"states must not contain {EXIT_STATE!r}; it is the reserved "
                    "terminal EXIT state."
                )
                states_ok = False
                continue
            if state in seen:
                errors.append(f"states contains duplicate level {state!r}.")
                states_ok = False
                continue
            seen.add(state)
            state_list.append(state)

    # --- matrix ------------------------------------------------------------
    if not isinstance(matrix, Mapping):
        errors.append(f"matrix must be a dict of dicts, got {matrix!r}.")
        return errors
    if len(matrix) == 0:
        errors.append("matrix must be non-empty (empty transition matrix).")
        return errors

    allowed_targets = set(state_list) | {EXIT_STATE}

    # Every from-state present; no unknown from-states.
    for state in state_list:
        if state not in matrix:
            errors.append(f"matrix is missing a row for from-state {state!r}.")
    for from_state in matrix:
        if states_ok and from_state not in state_list:
            errors.append(
                f"matrix row {from_state!r} is not one of the declared states "
                f"{state_list!r}."
            )

    # --- rows --------------------------------------------------------------
    for from_state, row in matrix.items():
        if not isinstance(row, Mapping):
            errors.append(
                f"matrix[{from_state!r}] must be a dict mapping target states "
                f"to probabilities, got {row!r}."
            )
            continue
        row_total = 0.0
        row_total_usable = True
        for target, probability in row.items():
            if not isinstance(target, str) or target == "":
                errors.append(
                    f"matrix[{from_state!r}] target names must be non-empty "
                    f"strings, got {target!r}."
                )
                row_total_usable = False
                continue
            if target not in allowed_targets:
                errors.append(
                    f"matrix[{from_state!r}] has unknown target state "
                    f"{target!r}; targets must be within "
                    f"{sorted(allowed_targets)!r}."
                )
            if not _is_real(probability):
                errors.append(
                    f"matrix[{from_state!r}][{target!r}] probability must be "
                    f"a real number, got {probability!r}."
                )
                row_total_usable = False
                continue
            p = float(probability)
            if not math.isfinite(p):
                errors.append(
                    f"matrix[{from_state!r}][{target!r}] probability must be "
                    f"finite, got {p!r}."
                )
                row_total_usable = False
                continue
            if p < 0.0:
                errors.append(
                    f"matrix[{from_state!r}][{target!r}] probability must "
                    f"not be negative, got {p!r}."
                )
            elif p > 1.0:
                errors.append(
                    f"matrix[{from_state!r}][{target!r}] probability must "
                    f"be within [0, 1], got {p!r}."
                )
            row_total += p
        if row_total_usable and abs(row_total - 1.0) > _ROW_SUM_TOL:
            errors.append(
                f"matrix row {from_state!r} sums to {row_total!r}, expected "
                f"1.0 within {_ROW_SUM_TOL}."
            )
    return errors


def apply_transitions(
    counts: dict[str, float], matrix: dict[str, dict[str, float]]
) -> dict[str, float]:
    """Apply a transition matrix to (fractional) counts, expectation-style.

    ``out[to] += counts[from] * p(from -> to)`` for every row/target.
    The result always contains every workforce state (the matrix rows,
    plus any target-only states) and the ``EXIT_STATE`` key holding the
    mass that left the workforce (0.0 when nothing exits), so
    ``sum(out.values()) == sum(counts.values())`` to within 1e-9 for a
    valid stochastic matrix.  Counts for a from-state missing from
    ``counts`` are treated as 0.

    Raises ``ValueError`` for an invalid matrix (see
    :func:`validate_transition_matrix`, with states taken as the matrix
    rows), for counts that are negative/non-finite/non-numeric, or for
    a count keyed by a state the matrix does not define.
    """
    if not isinstance(counts, Mapping):
        raise ValueError(f"counts must be a dict mapping levels to counts, got {counts!r}.")
    if not isinstance(matrix, Mapping) or len(matrix) == 0:
        raise ValueError(
            f"matrix must be a non-empty dict of dicts, got {matrix!r}; "
            f"validation errors: "
            f"{validate_transition_matrix(matrix, [])!r}."
        )

    # States are inferred from the matrix rows.  Rows are exhaustive by
    # construction here, but targets/probabilities/row-sums still need
    # checking, and a target that is not a row state is rejected.
    inferred_states = [key for key in matrix if isinstance(key, str) and key != ""]
    errors = validate_transition_matrix(matrix, inferred_states)  # type: ignore[arg-type]
    # Rows for a non-string/empty key cannot appear in inferred_states;
    # surface those through the same error channel.
    if len(inferred_states) != len(matrix):
        errors = list(errors) + [
            "matrix from-state names must be non-empty strings."
        ]
    if errors:
        raise ValueError(f"invalid transition matrix: {errors!r}.")

    clean_counts: dict[str, float] = {}
    for level, count in counts.items():
        if not isinstance(level, str) or level == "":
            raise ValueError(f"counts level names must be non-empty strings, got {level!r}.")
        if level == EXIT_STATE:
            raise ValueError(
                f"counts must not contain the reserved terminal state {EXIT_STATE!r}."
            )
        if level not in matrix:
            raise ValueError(
                f"counts contains level {level!r} which has no row in the "
                "transition matrix."
            )
        if not _is_real(count):
            raise ValueError(f"counts[{level!r}] must be a real number, got {count!r}.")
        value = float(count)
        if not math.isfinite(value):
            raise ValueError(f"counts[{level!r}] must be finite, got {value!r}.")
        if value < 0.0:
            raise ValueError(f"counts[{level!r}] must be >= 0, got {value!r}.")
        clean_counts[level] = value

    out: dict[str, float] = {}
    # Workforce states first (rows, in order, then target-only states in
    # encounter order); EXIT last.  Initialising at 0.0 guarantees every
    # state is present in the result even when its mass is zero.
    for state in inferred_states:
        out[state] = 0.0
    for row in matrix.values():
        for target in row:
            if target != EXIT_STATE and target not in out:
                out[target] = 0.0
    out[EXIT_STATE] = 0.0

    for from_state, row in matrix.items():
        available = clean_counts.get(from_state, 0.0)
        if available == 0.0:
            continue
        for target, probability in row.items():
            out[target] += available * float(probability)
    return out


def _total(value: object) -> float | None:
    """Sum a counts dict (or pass a scalar through); None if malformed."""
    if _is_real(value):
        result = float(value)  # type: ignore[arg-type]
        return result if math.isfinite(result) and result >= 0 else None
    if isinstance(value, Mapping):
        total = 0.0
        for item in value.values():
            if not _is_real(item):
                return None
            number = float(item)  # type: ignore[arg-type]
            if not math.isfinite(number) or number < 0:
                return None
            total += number
        return total if math.isfinite(total) else None
    return None


def check_conservation(before, after) -> bool:
    """Return True when total mass is conserved between two snapshots.

    ``before``/``after`` are normally counts dicts as consumed/produced
    by :func:`apply_transitions` (the ``after`` dict includes the
    ``EXIT_STATE`` mass); bare numeric totals are also accepted.  The
    totals must agree within ``1e-9`` (relative to the larger total, so
    large workforces are not failed on rounding dust).  Malformed
    input returns ``False`` rather than raising, like
    ``equity_insights.core.workforce.reconcile``.
    """
    before_total = _total(before)
    after_total = _total(after)
    if before_total is None or after_total is None:
        return False
    scale = max(1.0, abs(before_total), abs(after_total))
    return abs(before_total - after_total) <= _CONSERVATION_TOL * scale
