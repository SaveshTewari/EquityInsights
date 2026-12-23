"""Tests for equity_insights.core.transitions (transition matrices)."""

import pytest

from equity_insights.core.transitions import (
    EXIT_STATE,
    apply_transitions,
    check_conservation,
    validate_transition_matrix,
)

STATES = ["A", "B"]
HAND_MATRIX = {
    "A": {"A": 0.8, "B": 0.1, "EXIT": 0.1},
    "B": {"B": 0.9, "EXIT": 0.1},
}


def test_hand_matrix_case_and_conservation():
    counts = {"A": 100.0, "B": 50.0}
    assert validate_transition_matrix(HAND_MATRIX, STATES) == []
    out = apply_transitions(counts, HAND_MATRIX)
    # A: 100*0.8 = 80 stays. B: 100*0.1 (from A) + 50*0.9 = 10 + 45 = 55.
    # EXIT: 100*0.1 + 50*0.1 = 15 leaves the workforce.
    assert out["A"] == pytest.approx(80.0)
    assert out["B"] == pytest.approx(55.0)
    assert out[EXIT_STATE] == pytest.approx(15.0)
    assert sum(out.values()) == pytest.approx(sum(counts.values()), abs=1e-9)
    assert check_conservation(counts, out)


def test_fractional_counts_expectation_semantics():
    out = apply_transitions({"A": 10.5, "B": 0.0}, HAND_MATRIX)
    assert out["A"] == pytest.approx(8.4)
    assert out["B"] == pytest.approx(1.05)
    assert out[EXIT_STATE] == pytest.approx(1.05)
    assert check_conservation({"A": 10.5, "B": 0.0}, out)


def test_missing_count_state_treated_as_zero_and_exit_always_present():
    out = apply_transitions({"A": 100.0}, HAND_MATRIX)
    assert out["B"] == pytest.approx(10.0)
    assert out[EXIT_STATE] == pytest.approx(10.0)
    # No-exit matrix: EXIT key still present (at 0) and mass conserved.
    identity = {"A": {"A": 1.0}, "B": {"B": 1.0}}
    out2 = apply_transitions({"A": 3.0, "B": 4.0}, identity)
    assert out2 == {"A": 3.0, "B": 4.0, EXIT_STATE: 0.0}
    assert check_conservation({"A": 3.0, "B": 4.0}, out2)


def test_invalid_row_sum_point_nine():
    bad = {"A": {"A": 0.8, "EXIT": 0.1}, "B": {"B": 0.9, "EXIT": 0.1}}
    errors = validate_transition_matrix(bad, STATES)
    assert errors != []
    assert any("'A'" in e and "sums to 0.9" in e for e in errors)


def test_negative_probability_rejected():
    bad = {"A": {"A": 1.1, "B": -0.1}, "B": {"B": 1.0}}
    errors = validate_transition_matrix(bad, STATES)
    assert errors != []
    assert any("negative" in e for e in errors)
    assert any("[0, 1]" in e for e in errors)


def test_probability_above_one_rejected():
    bad = {"A": {"A": 1.5}, "B": {"B": 1.0}}
    errors = validate_transition_matrix(bad, STATES)
    assert any("[0, 1]" in e for e in errors)


def test_unknown_target_rejected():
    bad = {"A": {"C": 1.0}, "B": {"B": 1.0}}
    errors = validate_transition_matrix(bad, STATES)
    assert errors != []
    assert any("unknown target" in e and "'C'" in e for e in errors)


def test_missing_from_state_and_unknown_row_rejected():
    errors = validate_transition_matrix({"A": {"A": 1.0}}, STATES)
    assert any("missing" in e and "'B'" in e for e in errors)
    errors = validate_transition_matrix(
        {"A": {"A": 1.0}, "B": {"B": 1.0}, "C": {"C": 1.0}}, STATES
    )
    assert any("'C'" in e for e in errors)


def test_empty_matrix_and_empty_states_are_errors():
    assert validate_transition_matrix({}, STATES) != []
    assert validate_transition_matrix(HAND_MATRIX, []) != []
    assert validate_transition_matrix(None, STATES) != []


def test_row_sum_tolerance_boundary():
    # Within 1e-6 of 1.0 passes; outside fails.
    ok = {"A": {"A": 0.8, "B": 0.1, "EXIT": 0.1 + 5e-7}, "B": {"B": 1.0}}
    assert validate_transition_matrix(ok, STATES) == []
    bad = {"A": {"A": 0.8, "B": 0.1, "EXIT": 0.1 + 2e-6}, "B": {"B": 1.0}}
    assert validate_transition_matrix(bad, STATES) != []


def test_apply_transitions_raises_on_invalid_matrix():
    with pytest.raises(ValueError):
        apply_transitions({"A": 100.0, "B": 50.0}, {"A": {"A": 0.9}, "B": {"B": 1.0}})
    with pytest.raises(ValueError):
        apply_transitions({"A": 100.0, "B": 50.0}, {"A": {"C": 1.0}, "B": {"B": 1.0}})
    with pytest.raises(ValueError):
        apply_transitions({"A": 100.0, "B": 50.0}, {})


def test_apply_transitions_rejects_bad_counts():
    with pytest.raises(ValueError):
        apply_transitions({"A": -1.0, "B": 50.0}, HAND_MATRIX)
    with pytest.raises(ValueError):
        apply_transitions({"A": float("inf")}, HAND_MATRIX)
    with pytest.raises(ValueError):
        apply_transitions({"Z": 10.0}, HAND_MATRIX)
    with pytest.raises(ValueError):
        apply_transitions({EXIT_STATE: 10.0}, HAND_MATRIX)


def test_check_conservation_true_and_false():
    assert check_conservation({"A": 100.0, "B": 50.0}, {"A": 80.0, "B": 55.0, "EXIT": 15.0})
    assert not check_conservation({"A": 100.0, "B": 50.0}, {"A": 80.0, "B": 55.0})
    assert not check_conservation({"A": 100.0}, {"A": 99.0, "EXIT": 0.0})
    assert not check_conservation("nonsense", {"A": 1.0})
    assert check_conservation(150.0, 150.0)
