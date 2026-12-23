"""Independent hand-calculated tests for equity_insights.core.workforce.

Every expected number below is computed BY HAND in the comments from the
contract semantics (exits = opening * summed rate, promotions applied
post-exit, then recruitment).  Expected values are NEVER derived by
calling the code under test.
"""

from __future__ import annotations

import pytest

pytest.importorskip(
    "equity_insights.core.workforce",
    reason="equity_insights.core.workforce not yet available (teammate module)",
)

from equity_insights.core.workforce import (  # noqa: E402
    PeriodAssumptions,
    forecast_workforce,
    reconcile,
)

TOL = 1e-9


def pa(vr=0.0, ir=0.0, rr=0.0, recruitment=None, promotions=None):
    return PeriodAssumptions(
        voluntary_turnover_rate=vr,
        involuntary_turnover_rate=ir,
        retirement_rate=rr,
        recruitment_by_level=dict(recruitment or {}),
        promotions=dict(promotions or {}),
    )


def field(rec, name, default=None):
    if isinstance(rec, dict):
        return rec.get(name, default)
    return getattr(rec, name, default)


def records_of(result):
    recs = field(result, "records", None)
    if recs is None:
        recs = list(result)
    return list(recs)


def lvl(mapping, level):
    """Level value from a mapping/object, missing level = 0."""
    if mapping is None:
        return 0.0
    if isinstance(mapping, dict):
        return float(mapping.get(level, 0.0))
    return float(getattr(mapping, level, 0.0) or 0.0)


def approx(expected):
    return pytest.approx(expected, abs=TOL, rel=0.0)


# ---------------------------------------------------------------------------
# Spec hand case: opening {A:100, B:50}, vr=.10 ir=.02 rr=.04 (total .16)
#   exits: A = 100*.16 = 16 ; B = 50*.16 = 8
#   post-exit: A = 84 ; B = 42
#   promotion (A,B):10 -> A = 74 ; B = 52
#   recruitment {B:8}  -> A = 74 ; B = 60 ; total = 134
# ---------------------------------------------------------------------------

def test_hand_case_full_literal_numbers():
    opening = {"A": 100, "B": 50}
    result = forecast_workforce(
        opening,
        [pa(vr=0.10, ir=0.02, rr=0.04, recruitment={"B": 8},
            promotions={("A", "B"): 10})],
    )
    recs = records_of(result)
    assert len(recs) == 1
    rec = recs[0]
    assert field(rec, "opening_total") == approx(150)
    assert lvl(field(rec, "total_exits_by_level"), "A") == approx(16)
    assert lvl(field(rec, "total_exits_by_level"), "B") == approx(8)
    assert lvl(field(rec, "promotion_out_by_level"), "A") == approx(10)
    assert lvl(field(rec, "promotion_in_by_level"), "B") == approx(10)
    assert lvl(field(rec, "hires_by_level"), "B") == approx(8)
    assert lvl(field(rec, "hires_by_level"), "A") == approx(0)
    closing = field(rec, "closing_by_level")
    assert lvl(closing, "A") == approx(74)
    assert lvl(closing, "B") == approx(60)
    assert field(rec, "closing_total") == approx(134)


def test_hand_case_exits_only_no_promo_no_hires():
    # Post-exit only: A=84, B=42, total=126.
    result = forecast_workforce(
        {"A": 100, "B": 50}, [pa(vr=0.10, ir=0.02, rr=0.04)]
    )
    rec = records_of(result)[0]
    assert lvl(field(rec, "closing_by_level"), "A") == approx(84)
    assert lvl(field(rec, "closing_by_level"), "B") == approx(42)
    assert field(rec, "closing_total") == approx(126)


def test_hand_case_promo_only_splits_post_exit_pool():
    # A: 84-10=74 ; B: 42+10=52 ; total still 126 (promotions move, not create).
    result = forecast_workforce(
        {"A": 100, "B": 50},
        [pa(vr=0.10, ir=0.02, rr=0.04, promotions={("A", "B"): 10})],
    )
    rec = records_of(result)[0]
    assert lvl(field(rec, "closing_by_level"), "A") == approx(74)
    assert lvl(field(rec, "closing_by_level"), "B") == approx(52)
    assert field(rec, "closing_total") == approx(126)


# ---------------------------------------------------------------------------
# Multi-period compounding (hand computed)
# Single level A, opening 200.
#  P1: rate .10, hires 10 -> exits 20.0 ; closing 200-20+10 = 190
#  P2: rate .10, hires 10 -> exits 19.0 ; closing 190-19+10 = 181
#  P3: rate .10, hires 10 -> exits 18.1 ; closing 181-18.1+10 = 172.9
# ---------------------------------------------------------------------------

def test_multi_period_compounding_single_level():
    periods = [pa(vr=0.10, recruitment={"A": 10}) for _ in range(3)]
    result = forecast_workforce({"A": 200}, periods)
    recs = records_of(result)
    assert len(recs) == 3
    assert field(recs[0], "closing_total") == approx(190)
    assert field(recs[1], "closing_total") == approx(181)
    assert field(recs[2], "closing_total") == approx(172.9)
    # opening_total of period i+1 must chain from closing of period i
    assert field(recs[1], "opening_total") == approx(190)
    assert field(recs[2], "opening_total") == approx(181)
    assert lvl(field(recs[2], "total_exits_by_level"), "A") == approx(18.1)


# ---------------------------------------------------------------------------
# Multi-period two-level (hand computed)
# Opening {A:100, B:50}
#  P1: vr.10 ir.02 rr.04 (=.16), promo A->B 10, hire B 8
#      exits A16 B8; post A84 B42; promo -> A74 B52; hires -> A74 B60 (134)
#  P2: vr.05 ir.05 rr0 (=.10), promo A->B 4, no hires
#      exits A7.4 B6.0; post A66.6 B54.0; promo -> A62.6 B58.0 (120.6)
#  P3: vr0 ir0 rr.20 (=.20), no promo, hire A 5
#      exits A12.52 (62.6*.2) B11.6 (58*.2); post A50.08 B46.4; hire -> A55.08 B46.4
#      total = 101.48
# ---------------------------------------------------------------------------

def test_multi_period_two_level_hand_computed():
    periods = [
        pa(vr=0.10, ir=0.02, rr=0.04, recruitment={"B": 8},
           promotions={("A", "B"): 10}),
        pa(vr=0.05, ir=0.05, rr=0.0, promotions={("A", "B"): 4}),
        pa(rr=0.20, recruitment={"A": 5}),
    ]
    result = forecast_workforce({"A": 100, "B": 50}, periods)
    recs = records_of(result)
    assert len(recs) == 3
    c1 = field(recs[0], "closing_by_level")
    assert lvl(c1, "A") == approx(74) and lvl(c1, "B") == approx(60)
    c2 = field(recs[1], "closing_by_level")
    assert lvl(c2, "A") == approx(62.6) and lvl(c2, "B") == approx(58.0)
    assert field(recs[1], "closing_total") == approx(120.6)
    c3 = field(recs[2], "closing_by_level")
    assert lvl(c3, "A") == approx(55.08) and lvl(c3, "B") == approx(46.4)
    assert field(recs[2], "closing_total") == approx(101.48)
    assert lvl(field(recs[1], "total_exits_by_level"), "A") == approx(7.4)
    assert lvl(field(recs[2], "total_exits_by_level"), "B") == approx(11.6)


# ---------------------------------------------------------------------------
# Invariants
# ---------------------------------------------------------------------------

def test_promotions_never_change_total():
    opening = {"A": 120, "B": 80, "C": 40}
    base = [pa(vr=0.08, ir=0.02, rr=0.03, recruitment={"A": 15, "C": 2})
            for _ in range(3)]
    with_promo = [
        pa(vr=0.08, ir=0.02, rr=0.03, recruitment={"A": 15, "C": 2},
           promotions={("A", "B"): 20, ("B", "C"): 9}) for _ in range(3)
    ]
    r_base = records_of(forecast_workforce(opening, base))
    r_promo = records_of(forecast_workforce(opening, with_promo))
    for rb, rp in zip(r_base, r_promo):
        assert field(rb, "closing_total") == approx(field(rp, "closing_total"))
    # ...but levels genuinely moved in the promo run
    assert lvl(field(r_promo[0], "closing_by_level"), "A") != approx(
        lvl(field(r_base[0], "closing_by_level"), "A")
    )


def test_exits_hires_identity_every_period():
    opening = {"A": 100, "B": 50}
    periods = [
        pa(vr=0.10, ir=0.02, rr=0.04, recruitment={"B": 8},
           promotions={("A", "B"): 10}),
        pa(vr=0.05, ir=0.05, recruitment={"A": 3},
           promotions={("B", "A"): 2}),
        pa(rr=0.20),
    ]
    recs = records_of(forecast_workforce(opening, periods))
    prev_opening = dict(opening)
    for rec in recs:
        exits = field(rec, "total_exits_by_level") or {}
        hires = field(rec, "hires_by_level") or {}
        total_exits = sum(float(v) for v in exits.values()) if isinstance(exits, dict) else 0.0
        total_hires = sum(float(v) for v in hires.values()) if isinstance(hires, dict) else 0.0
        # total identity: closing = opening - exits + hires
        assert field(rec, "closing_total") == approx(
            field(rec, "opening_total") - total_exits + total_hires
        )
        # per-level identity incl. promotions, vs chained opening
        for level, opening_n in prev_opening.items():
            expected = (
                opening_n
                - lvl(exits, level)
                - lvl(field(rec, "promotion_out_by_level"), level)
                + lvl(field(rec, "promotion_in_by_level"), level)
                + lvl(hires, level)
            )
            assert lvl(field(rec, "closing_by_level"), level) == approx(expected)
        prev_opening = {
            k: lvl(field(rec, "closing_by_level"), k)
            for k in field(rec, "closing_by_level")
        } if isinstance(field(rec, "closing_by_level"), dict) else prev_opening


def test_zero_opening_stays_zero_without_recruitment():
    result = forecast_workforce(
        {"A": 0, "B": 0},
        [pa(vr=0.5, ir=0.1, rr=0.1), pa(vr=0.1, ir=0.1, rr=0.1)],
    )
    for rec in records_of(result):
        assert field(rec, "closing_total") == approx(0)
        assert lvl(field(rec, "closing_by_level"), "A") == approx(0)
        assert lvl(field(rec, "closing_by_level"), "B") == approx(0)


def test_empty_opening_no_recruitment_stays_zero():
    result = forecast_workforce({}, [pa(vr=0.1)])
    recs = records_of(result)
    assert field(recs[0], "closing_total") == approx(0)


def test_hiring_freeze_closing_equals_opening_minus_exits():
    # vr.10 ir.10 rr.10 = .30 ; A:100-30=70 ; B:50-15=35
    result = forecast_workforce(
        {"A": 100, "B": 50},
        [pa(vr=0.10, ir=0.10, rr=0.10, recruitment={}, promotions={})],
    )
    rec = records_of(result)[0]
    assert lvl(field(rec, "closing_by_level"), "A") == approx(70)
    assert lvl(field(rec, "closing_by_level"), "B") == approx(35)
    assert field(rec, "closing_total") == approx(105)


def test_recruitment_to_new_level_creates_it():
    # Opening only A=10, no exits, hire C=5 -> A10 C5 total15
    result = forecast_workforce({"A": 10}, [pa(recruitment={"C": 5})])
    rec = records_of(result)[0]
    assert lvl(field(rec, "closing_by_level"), "C") == approx(5)
    assert field(rec, "closing_total") == approx(15)


def test_promotion_to_new_level_creates_it():
    # A=50, promote 10 A->B, no exits/hires -> A40 B10 total50
    result = forecast_workforce(
        {"A": 50}, [pa(promotions={("A", "B"): 10})]
    )
    rec = records_of(result)[0]
    assert lvl(field(rec, "closing_by_level"), "A") == approx(40)
    assert lvl(field(rec, "closing_by_level"), "B") == approx(10)
    assert field(rec, "closing_total") == approx(50)


def test_no_periods_returns_no_records():
    result = forecast_workforce({"A": 10}, [])
    assert records_of(result) == []


def test_fractional_counts_reconcile_within_1e9():
    # A opening 100.5, exit rate .13 -> exits 13.065, post 87.435
    # B opening 33.3, exits 4.329, post 28.971; promo A->B 7.25 -> A 80.185 B 36.221
    # hire A 2.5 -> A 82.685 B 36.221 total 118.906
    result = forecast_workforce(
        {"A": 100.5, "B": 33.3},
        [pa(vr=0.10, ir=0.03, rr=0.0, recruitment={"A": 2.5},
            promotions={("A", "B"): 7.25})],
    )
    rec = records_of(result)[0]
    closing = field(rec, "closing_by_level")
    assert lvl(closing, "A") == approx(82.685)
    assert lvl(closing, "B") == approx(36.221)
    assert field(rec, "closing_total") == approx(118.906)
    assert reconcile(result) is True


def test_reconcile_true_on_hand_cases():
    for periods in (
        [pa(vr=0.10, ir=0.02, rr=0.04, recruitment={"B": 8},
            promotions={("A", "B"): 10})],
        [pa(vr=0.10, recruitment={"A": 10})] * 3,
        [pa()],
    ):
        result = forecast_workforce({"A": 100, "B": 50}, periods)
        assert reconcile(result) is True


def test_rates_sum_to_exactly_one_allowed_all_exit():
    # vr.6 ir.3 rr.1 = 1.0 -> everyone exits; hire B 4 -> A0 B4 total4
    result = forecast_workforce(
        {"A": 100, "B": 50},
        [pa(vr=0.6, ir=0.3, rr=0.1, recruitment={"B": 4})],
    )
    rec = records_of(result)[0]
    assert lvl(field(rec, "closing_by_level"), "A") == approx(0)
    assert lvl(field(rec, "closing_by_level"), "B") == approx(4)
    assert field(rec, "closing_total") == approx(4)


# ---------------------------------------------------------------------------
# Validation / error cases
# ---------------------------------------------------------------------------

def test_rates_sum_above_one_raises():
    with pytest.raises(ValueError):
        forecast_workforce({"A": 100}, [pa(vr=0.6, ir=0.5, rr=0.1)])


def test_single_rate_above_one_raises():
    with pytest.raises(ValueError):
        pa(vr=1.5) if False else forecast_workforce({"A": 100}, [pa(vr=1.5)])


def test_negative_rate_raises():
    with pytest.raises(ValueError):
        forecast_workforce({"A": 100}, [pa(vr=-0.1)])


def test_promotion_exceeding_availability_raises():
    # Only 10 at A, promoting 11 with zero exits.
    with pytest.raises(ValueError):
        forecast_workforce({"A": 10, "B": 0}, [pa(promotions={("A", "B"): 11})])


def test_promotion_exceeding_post_exit_availability_raises():
    # A=100, exit rate .16 -> post-exit pool 84; promoting 85 must raise.
    with pytest.raises(ValueError):
        forecast_workforce(
            {"A": 100, "B": 50},
            [pa(vr=0.10, ir=0.02, rr=0.04, promotions={("A", "B"): 85})],
        )


def test_promotion_from_unknown_level_raises():
    with pytest.raises(ValueError):
        forecast_workforce({"A": 10}, [pa(promotions={("ZZZ", "A"): 1})])


def test_negative_opening_raises():
    with pytest.raises(ValueError):
        forecast_workforce({"A": -5, "B": 10}, [pa()])


def test_negative_recruitment_raises():
    with pytest.raises(ValueError):
        forecast_workforce({"A": 10}, [pa(recruitment={"A": -1})])


def test_negative_promotion_raises():
    with pytest.raises(ValueError):
        forecast_workforce({"A": 10, "B": 0}, [pa(promotions={("A", "B"): -1})])
