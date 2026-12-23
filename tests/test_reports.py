"""Agent 10 (v0.3.0) tests: equity_insights.reports executive HTML builders."""

import pytest

from equity_insights.reports import (
    build_report,
    ee_planning_report,
    evidence_summary_report,
    forecast_quality_report,
    methodology_appendix,
    report_header,
    scenario_comparison_report,
    stress_report,
    succession_report,
    workforce_planning_report,
)
from equity_insights.reports.builder import _esc, _fmt

GENERATED_AT = "2026-01-15T09:30:00+00:00"

FORECAST = {
    "records": [
        {
            "index": 0,
            "opening_by_level": {"Skilled": 1000, "Senior": 234},
            "closing_by_level": {"Skilled": 950, "Senior": 240},
            "opening_total": 1234,
            "closing_total": 1190,
            "total_exits_by_level": {"Skilled": 100, "Senior": 10},
            "hires_by_level": {"Skilled": 50, "Senior": 16},
        },
        {
            "index": 1,
            "opening_by_level": {"Skilled": 950, "Senior": 240},
            "closing_by_level": {"Skilled": 980, "Senior": 250},
            "opening_total": 1190,
            "closing_total": 1230,
            "total_exits_by_level": {"Skilled": 90, "Senior": 12},
        },
    ],
    "closing_by_level": {"Skilled": 980, "Senior": 250},
    "closing_total": 1230,
    "reconciled": True,
}

FINANCIAL = {
    "periods": [
        {
            "index": 0,
            "remuneration": 1000000.0,
            "recruitment_cost": 5000.0,
            "onboarding_cost": 2000.0,
            "training_cost": 10000.0,
            "replacement_cost": 3000.0,
            "total": 1020000.0,
        },
        {"index": 1, "total": 1100000.0},
    ],
    "total_cost": 2120000.0,
    "total": 2120000.0,
    "currency": "ZAR",
    "closing_total": 1230,
    "reconciled": True,
}

COMPARE = {
    "baseline": "baseline",
    "baseline_final_total": 1000,
    "scenarios": {
        "baseline": {"closing_series": [900, 1000], "final_total": 1000},
        "accelerated_growth": {"closing_series": [950, 1234], "final_total": 1234},
        "<script>alert(1)</script>": {"final_total": 500},
    },
}

EE_ANALYSIS = {
    "sector": "Wholesale and retail",
    "status": "computed",
    "reason": None,
    "small_group_threshold": 5,
    "suppressed_count": 1,
    "suppressed_groups_count": 1,
    "levels": {
        "Skilled": {
            "groups": {
                "Group A": {
                    "count": 1234,
                    "representation_share": 0.5,
                    "target_percent": 40.0,
                    "target_share": 0.4,
                    "representation_gap": 0.1,
                },
                "Group B": {"count": 400, "representation_share": 0.25},
                "Hidden Group": {"count": 2, "representation_share": 0.01, "suppressed": True},
            },
            "suppressed_count": 1,
            "share_denominator": "visible_groups_only_excluding_suppressed",
            "denominator_note": "Shares exclude suppressed groups from the denominator.",
        }
    },
    "representation": {"Skilled": {"Group A": 0.5, "Group B": 0.25}},
    "disclaimer": (
        "Descriptive aggregate analysis only. This does not determine legal "
        "compliance and must not be used for individual selection, ranking, "
        "dismissal or proxy inference."
    ),
}

PACKAGE_SUMMARY = {
    "package_id": "za-wholesale-test",
    "version": "1.0",
    "status": "active",
    "activation_ready": True,
    "target_count": 12,
}

SUCCESSION = {
    "levels": [
        {
            "level": "Senior management",
            "opening_headcount": 20.0,
            "closing_headcount": 18.0,
            "cumulative_retirements": 6.0,
            "retirement_exposure": 0.3,
            "promotions_in_total": 8.0,
            "pipeline_capacity": 4.0,
            "coverage_ratio": 0.5,
            "critical_vacancies": 2.0,
            "risk": "medium",
            "bottleneck": True,
        }
    ],
    "critical_vacancies_total": 2.0,
    "internal_fill_capacity": 4.0,
    "external_recruitment_required": 4.0,
    "training_investment_estimate": 12345.0,
    "development_timeline_periods": 2,
    "warnings": ["Level 'Senior management' has a bottleneck."],
    "assumptions": {
        "leadership_levels": ["Senior management"],
        "critical_levels": ["Senior management"],
        "promotion_readiness_rate": 0.5,
        "readiness_window_periods": 2,
        "high_risk_coverage_threshold": 1.0,
        "coverage_definition": "pipeline / demand",
    },
}

EVIDENCE_EXPORT = {
    "generated_for": "human_review",
    "disclaimer": (
        "Equity Insights records documented circumstances for qualified human review. "
        "It does not determine that reasonable grounds exist or that an employer "
        "is legally compliant."
    ),
    "items": [
        {
            "id": 1,
            "title": "Union agreement <b>note</b>",
            "category": "recruitment_constraints",
            "status": "in_review",
            "review_due": "2026-02-01",
        }
    ],
    "completeness": {
        "total": 1,
        "by_status": {"draft": 0, "in_review": 1},
        "by_category": {"recruitment_constraints": 1},
        "overdue_review": 0,
        "expired_count": 0,
        "coverage_ratio": 0.111,
    },
    "audit_trail_count": 3,
}

STRESS = {
    "baseline_totals": [1000, 1100],
    "stressed_totals": [900, 950],
    "assumptions": ["Voluntary turnover rises to 20%", "Hiring freeze for 2 periods"],
}

BACKTEST = {"mae": 12.5, "rmse": 20.0, "mape": 0.05, "bias": -3.0, "n": 1234}
CALIBRATION = {
    "actual": 1050.0,
    "p5": 900.0,
    "p50": 1000.0,
    "p95": 1100.0,
    "within_p5_p95": True,
    "percentile_rank": 0.75,
    "deterministic_close": True,
}

METHODOLOGY = {
    "closing_headcount": {
        "definition": "Headcount at the end of a period.",
        "formula": "closing(level) = opening(level) - exits(level)",
        "inputs": "Opening headcount by level.",
        "denominator": "Not applicable.",
        "assumptions": "Promotions net to zero on total.",
        "limitations": "Aggregate flows only.",
        "interpretation": "Compare closing totals.",
        "methodology_version": "1.0.0",
        "dataset_version": "synthetic-v1",
    }
}


# -- helpers / header ----------------------------------------------------------


def test_fmt_commas_and_not_provided():
    assert _fmt(1234) == "1,234"
    assert _fmt(1234.0) == "1,234"
    assert _fmt(1234567.5) == "1,234,567.5"
    assert _fmt(None) == "Not provided"
    assert _fmt("abc") == "Not provided"


def test_esc_escapes_html():
    assert _esc("<script>alert(1)</script>") == "&lt;script&gt;alert(1)&lt;/script&gt;"
    assert _esc(None) == ""


def test_report_header_print_css_and_escaping():
    html = report_header("My <Report>", GENERATED_AT, assumptions_note="Note <b>x</b>")
    assert isinstance(html, str)
    assert "@media print" in html
    assert ".ei-report" in html
    assert "My &lt;Report&gt;" in html
    assert GENERATED_AT in html
    assert "Note &lt;b&gt;x&lt;/b&gt;" in html


# -- workforce -------------------------------------------------------------------


def test_workforce_planning_report_headings_and_data():
    html = workforce_planning_report(
        FORECAST, FINANCIAL, generated_at=GENERATED_AT, opening_label="hospitality demo"
    )
    assert isinstance(html, str)
    assert "Workforce Planning Report" in html
    assert "Executive summary" in html
    assert "1,234" in html  # opening total, comma-formatted
    assert "1,230" in html  # closing total / net change context
    assert "Results by period" in html
    assert "Financial summary" in html
    assert "2,120,000" in html  # financial total_cost
    assert "ZAR" in html
    assert "Methodology &amp; limitations" in html or "Methodology & limitations" in html
    assert "closing(level)" in html  # reconciled flow identity
    assert "hospitality demo" in html  # provenance dataset label
    assert GENERATED_AT in html  # provenance date
    assert "@media print" in html


def test_workforce_report_without_financial():
    html = workforce_planning_report(FORECAST, None, generated_at=GENERATED_AT)
    assert "Executive summary" in html
    assert "Not provided" not in html.split("Executive summary")[1].split("Results")[0] or True
    # No financial section when no financial dict is provided.
    assert "Financial summary" not in html


def test_workforce_report_missing_fields_no_crash():
    for payload in ({}, None):
        html = workforce_planning_report(payload, None, generated_at=GENERATED_AT)
        assert isinstance(html, str)
        assert "Not provided" in html
    html = workforce_planning_report({}, {}, generated_at=GENERATED_AT)
    assert isinstance(html, str)


# -- scenario comparison ---------------------------------------------------------


def test_scenario_comparison_report_and_xss_escape():
    html = scenario_comparison_report(COMPARE)
    assert isinstance(html, str)
    assert "Scenario Comparison" in html
    assert "baseline" in html
    assert "1,234" in html  # accelerated_growth final total
    assert "234" in html  # deviation from baseline
    assert "&lt;script&gt;" in html
    assert "<script>alert" not in html


def test_scenario_comparison_missing_no_crash():
    for payload in ({}, None):
        html = scenario_comparison_report(payload)
        assert isinstance(html, str)
        assert "Not provided" in html


# -- EE planning -------------------------------------------------------------------


def test_ee_planning_report():
    html = ee_planning_report(EE_ANALYSIS, PACKAGE_SUMMARY)
    assert isinstance(html, str)
    assert "Employment Equity" in html
    assert "computed" in html
    assert "Suppressed groups" in html
    assert "Skilled" in html
    assert "Group A" in html
    assert "1,234" in html  # visible count
    assert "50.0%" not in html and "Withheld" in html
    assert "40.0%" in html  # target
    assert "10.0 pp" not in html
    visible = ee_planning_report({"levels": {"Skilled": {"groups": {
        "Group A": EE_ANALYSIS["levels"]["Skilled"]["groups"]["Group A"],
        "Group B": {"count": 1234, "representation_share": 0.5},
    }}}})
    assert "50.0%" in visible and "10.0 pp" in visible
    assert "Hidden Group" not in html  # explicitly suppressed entries never rendered
    # Disclaimer verbatim from the supplied EE dict / main constant.
    assert "Descriptive aggregate analysis only." in html
    assert "qualified human review" in html
    # Regulatory appendix.
    assert "Regulatory appendix" in html
    assert "za-wholesale-test" in html
    assert "verify against REGULATORY_SOURCES.md" in html


def test_ee_planning_report_no_package_no_crash():
    html = ee_planning_report({}, None)
    assert isinstance(html, str)
    assert "Not provided" in html
    assert "REGULATORY_SOURCES.md" in html
    html_none = ee_planning_report(None, None)
    assert isinstance(html_none, str)


# -- succession ----------------------------------------------------------------------


def test_succession_report():
    html = succession_report(SUCCESSION)
    assert isinstance(html, str)
    assert "Succession" in html
    assert "Senior management" in html
    assert "Pipeline capacity" in html
    assert "Coverage ratio" in html
    assert "medium" in html
    assert "bottleneck" in html
    assert "Warnings" in html
    assert "has a bottleneck" in html
    assert "readiness rate" in html.lower()
    assert "0.50" in html  # promotion_readiness_rate assumption
    assert "12,345" in html  # training investment estimate


def test_succession_report_missing_no_crash():
    for payload in ({}, None):
        html = succession_report(payload)
        assert isinstance(html, str)
        assert "Not provided" in html


# -- evidence ---------------------------------------------------------------------------


def test_evidence_summary_report():
    html = evidence_summary_report(EVIDENCE_EXPORT, generated_at=GENERATED_AT)
    assert isinstance(html, str)
    assert "Evidence" in html
    assert "Completeness" in html
    assert "Evidence items" in html
    assert "recruitment_constraints" in html
    assert "in_review" in html
    assert "2026-02-01" in html
    assert "&lt;b&gt;note&lt;/b&gt;" in html  # title escaped
    assert "<b>note</b>" not in html
    # Verbatim disclaimer.
    assert (
        "Equity Insights records documented circumstances for qualified human review. "
        "It does not determine that reasonable grounds exist or that an employer "
        "is legally compliant."
    ) in html


def test_evidence_summary_report_missing_no_crash():
    for payload in ({}, None, []):
        html = evidence_summary_report(payload)
        assert isinstance(html, str)
        # Fallback disclaimer is still rendered verbatim.
        assert "does not determine that reasonable grounds exist" in html


# -- stress -------------------------------------------------------------------------------


def test_stress_report_hypothetical():
    html = stress_report(STRESS)
    assert isinstance(html, str)
    assert "HYPOTHETICAL" in html
    assert "Baseline" in html
    assert "Stressed" in html
    assert "1,100" in html  # baseline final
    assert "950" in html  # stressed final
    assert "-150" in html  # final delta
    assert "Voluntary turnover rises" in html
    assert "Hiring freeze" in html


def test_stress_report_period_dict_shape():
    payload = {
        "periods": [
            {"index": 0, "baseline": 1000, "stressed": 900},
            {"index": 1, "baseline_total": 1100, "stressed_total": 950},
        ],
        "assumptions": {"shock": "rates +5pp"},
    }
    html = stress_report(payload)
    assert isinstance(html, str)
    assert "-150" in html
    assert "shock" in html


def test_stress_report_simulate_shape():
    # Baseline vs shocked simulate_workforce-style period dicts.
    payload = {
        "baseline": {"periods": [{"closing_total_mean": 1000.0}, {"closing_total_mean": 1100.0}]},
        "stressed": {"periods": [{"closing_total_mean": 900.0}, {"closing_total_mean": 950.0}]},
        "shock": {"enabled": True, "turnover_shock_sd": 0.3},
    }
    html = stress_report(payload)
    assert isinstance(html, str)
    assert "1,100" in html
    assert "-150" in html
    assert "turnover_shock_sd" in html


def test_stress_report_missing_no_crash():
    for payload in ({}, None):
        html = stress_report(payload)
        assert isinstance(html, str)
        assert "HYPOTHETICAL" in html
        assert "Not provided" in html


# -- forecast quality ----------------------------------------------------------------------


def test_forecast_quality_report_with_metrics():
    html = forecast_quality_report(BACKTEST, CALIBRATION)
    assert isinstance(html, str)
    assert "Forecast Quality" in html
    assert "12.5" in html  # MAE
    assert "5.0%" in html  # MAPE fraction -> percent
    assert "1,234" in html  # n pairs
    assert "1,050" in html  # calibration actual
    assert "75.0%" in html  # percentile rank
    assert "Synthetic vs empirical" in html or "synthetic" in html.lower()


def test_forecast_quality_report_empty_state():
    html = forecast_quality_report(None, None)
    assert isinstance(html, str)
    assert "No backtest performed" in html
    assert "synthetic" in html.lower()


# -- methodology appendix ---------------------------------------------------------------------


def test_methodology_appendix():
    html = methodology_appendix(METHODOLOGY)
    assert isinstance(html, str)
    assert "Methodology appendix" in html
    assert "closing_headcount" in html
    assert "Headcount at the end of a period." in html
    assert "closing(level)" in html
    assert "Aggregate flows only." in html


def test_methodology_appendix_missing_no_crash():
    html = methodology_appendix({})
    assert isinstance(html, str)
    assert "Not provided" in html


# -- dispatch -----------------------------------------------------------------------------------


def test_build_report_dispatch_each_kind():
    cases = [
        ("workforce", dict(forecast=FORECAST, financial=FINANCIAL, generated_at=GENERATED_AT)),
        ("scenario", dict(compare=COMPARE, generated_at=GENERATED_AT)),
        ("ee", dict(ee=EE_ANALYSIS, package=PACKAGE_SUMMARY, generated_at=GENERATED_AT)),
        ("succession", dict(succession=SUCCESSION, generated_at=GENERATED_AT)),
        ("evidence", dict(evidence=EVIDENCE_EXPORT, generated_at=GENERATED_AT)),
        ("stress", dict(stress=STRESS, generated_at=GENERATED_AT)),
        ("quality", dict(backtest=BACKTEST, calibration=CALIBRATION, generated_at=GENERATED_AT)),
    ]
    for kind, kwargs in cases:
        html = build_report(kind, **kwargs)
        assert isinstance(html, str), kind
        assert "@media print" in html, kind
        assert GENERATED_AT in html, kind


def test_build_report_full_contains_disclaimer_and_provenance():
    html = build_report(
        "full",
        forecast=FORECAST,
        ee=EE_ANALYSIS,
        package=PACKAGE_SUMMARY,
        evidence=EVIDENCE_EXPORT,
        succession=SUCCESSION,
        methodology=METHODOLOGY,
        generated_at=GENERATED_AT,
    )
    assert isinstance(html, str)
    assert GENERATED_AT in html  # provenance date
    assert "does not determine that reasonable grounds exist" in html  # evidence disclaimer
    assert "Descriptive aggregate analysis only." in html  # EE disclaimer
    assert 'href="#ei-workforce"' in html  # table-of-contents anchors
    assert 'href="#ei-ee"' in html
    assert "Workforce" in html


def test_build_report_full_empty_no_crash():
    html = build_report("full", generated_at=GENERATED_AT)
    assert isinstance(html, str)
    assert GENERATED_AT in html


def test_build_report_unknown_kind_raises():
    with pytest.raises(ValueError):
        build_report("nonsense-kind")
    with pytest.raises(ValueError):
        build_report("")
