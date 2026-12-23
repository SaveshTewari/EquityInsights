"""Tests for equity_insights.interop (contracts v1.1 superset of dataio v1.0)."""

from __future__ import annotations

import copy
import math

import pytest

from equity_insights.interop import (
    CONTRACT_VERSION,
    SUPPORTED_VERSIONS,
    LevelClassification,
    load_fixture,
    validate_all_fixtures,
    validate_contract,
)
from equity_insights.interop.contracts import (
    ScenarioEnvelope,
    WorkforceMovementsV1,
    WorkforceSnapshotV1,
    compatibility,
    movements_to_contract,
    recruitment_pipeline_aggregate,
    snapshot_to_contract,
    vacancy_turnover_summary,
)
from equity_insights.interop.validate import validate_file
from equity_insights.synthetic import OCCUPATIONAL_LEVELS, hospitality_demo

PROV = {
    "source": "synthetic-fixture",
    "generated_at": "2026-12-14",
    "dataset_id": "synthetic-test",
}


def _snapshot_payload(**overrides):
    payload = {
        "kind": "workforce_snapshot",
        "by_level": {"Top management": 6, "Unskilled": 46},
        "by_department": {"Front Office": 20, "Housekeeping": 32},
        "total_headcount": 52,
        "row_count": 4,
    }
    payload.update(overrides)
    return payload


def _movement_row(level="Skilled technical", **overrides):
    row = {
        "period": "2026-01",
        "occupational_level": level,
        "opening": 100,
        "voluntary_exits": 5,
        "involuntary_exits": 1,
        "retirements": 1,
        "promotions_in": 6,
        "promotions_out": 2,
        "hires": 4,
        # 100 - 5 - 1 - 1 - 2 + 6 + 4 = 101
        "closing_implied": 101,
    }
    row.update(overrides)
    return row


def _movements_payload(**overrides):
    payload = {
        "kind": "workforce_movements",
        "periods": ["2026-01"],
        "opening_by_level": {"Skilled technical": 100},
        "closing_by_level": {"Skilled technical": 101},
        "rows": [_movement_row()],
    }
    payload.update(overrides)
    return payload


# ---------------------------------------------------------------- contract meta

def test_contract_version_is_11_superset_of_10():
    assert CONTRACT_VERSION == "1.1"
    assert SUPPORTED_VERSIONS == ["1.0", "1.1"]


def test_level_classification_matches_synthetic_no_drift():
    assert LevelClassification == [
        "Top management", "Senior management", "Professionally qualified",
        "Skilled technical", "Semi-skilled", "Unskilled",
    ]
    assert LevelClassification == list(OCCUPATIONAL_LEVELS)


# ---------------------------------------------------------------- fixtures

@pytest.mark.parametrize("name", ["snapshot", "movements", "scenario"])
def test_each_fixture_validates_clean(name):
    assert validate_contract(load_fixture(name)) == []


def test_all_fixtures_validate_clean():
    results = validate_all_fixtures()
    assert set(results) == {"snapshot", "movements", "scenario"}
    assert all(errors == [] for errors in results.values())


def test_fixture_provenance_is_synthetic_fixture():
    for name in ("snapshot", "movements", "scenario"):
        prov = load_fixture(name)["provenance"]
        assert prov["source"] == "synthetic-fixture"
        assert prov["generated_at"] == "2026-12-14"


def test_snapshot_fixture_totals_352():
    snap = load_fixture("snapshot")
    assert sum(snap["by_level"].values()) == 352
    assert sum(snap["by_department"].values()) == 352
    assert snap["total_headcount"] == 352


def test_movements_fixture_two_periods_flow_consistent():
    mov = load_fixture("movements")
    assert mov["periods"] == ["2026-01", "2026-02"]
    assert len(mov["rows"]) == 12
    for row in mov["rows"]:
        expected = (row["opening"] - row["voluntary_exits"]
                    - row["involuntary_exits"] - row["retirements"]
                    - row["promotions_out"] + row["promotions_in"]
                    + row["hires"])
        assert row["closing_implied"] == pytest.approx(expected)
    # promotions balance within each period (internal moves net to zero)
    for period in mov["periods"]:
        rows = [r for r in mov["rows"] if r["period"] == period]
        assert sum(r["promotions_in"] for r in rows) == \
            sum(r["promotions_out"] for r in rows)


def test_load_fixture_accepts_json_suffix_and_rejects_paths():
    assert load_fixture("snapshot.json") == load_fixture("snapshot")
    with pytest.raises(ValueError):
        load_fixture("../contracts")
    with pytest.raises(ValueError):
        load_fixture("sub/snapshot")
    with pytest.raises(FileNotFoundError):
        load_fixture("does-not-exist")


def test_validate_file_missing_and_malformed(tmp_path):
    assert validate_file(tmp_path / "nope.json") != []
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert "invalid JSON" in validate_file(bad)[0]


# ---------------------------------------------------------------- validate_contract

def test_tampered_closing_implied_caught():
    mov = copy.deepcopy(load_fixture("movements"))
    mov["rows"][0]["closing_implied"] += 1
    errors = validate_contract(mov)
    assert errors
    assert any("closing_implied" in e for e in errors)


def test_unknown_level_caught_in_snapshot_and_rows():
    snap = snapshot_to_contract(
        _snapshot_payload(by_level={"Wizard": 3}), PROV)
    assert any("unknown occupational level" in e for e in validate_contract(snap))

    mov = movements_to_contract(
        _movements_payload(rows=[_movement_row(level="Wizard")]), PROV)
    assert any("unknown occupational level" in e for e in validate_contract(mov))


def test_unknown_kind_and_version_caught():
    obj = snapshot_to_contract(_snapshot_payload(), PROV)
    obj["kind"] = "employees"
    assert any("unknown kind" in e for e in validate_contract(obj))

    obj = snapshot_to_contract(_snapshot_payload(), PROV)
    obj["schema_version"] = "2.0"
    assert any("unsupported schema_version" in e for e in validate_contract(obj))


def test_negative_and_nonfinite_counts_caught():
    obj = snapshot_to_contract(_snapshot_payload(total_headcount=-1), PROV)
    assert any("total_headcount" in e for e in validate_contract(obj))

    obj = snapshot_to_contract(_snapshot_payload(), PROV)
    obj["by_level"]["Top management"] = math.inf
    assert any("finite" in e for e in validate_contract(obj))

    obj = snapshot_to_contract(_snapshot_payload(), PROV)
    obj["by_level"]["Top management"] = math.nan
    assert any("finite" in e for e in validate_contract(obj))


def test_missing_and_mistyped_required_fields_caught():
    obj = snapshot_to_contract(_snapshot_payload(), PROV)
    del obj["by_level"]
    assert any("by_level is required" in e for e in validate_contract(obj))

    obj = snapshot_to_contract(_snapshot_payload(), PROV)
    obj["row_count"] = "four"
    assert any("row_count" in e for e in validate_contract(obj))

    assert validate_contract(["not", "a", "dict"]) != []
    assert validate_contract(None) != []


def test_provenance_optional_in_10_required_in_11():
    # 1.0-shaped payload (no provenance) remains valid under 1.0...
    v10 = _snapshot_payload()
    v10["schema_version"] = "1.0"
    assert "provenance" not in v10
    assert validate_contract(v10) == []

    # ...the same shape stamped 1.1 without provenance is invalid...
    v11 = copy.deepcopy(v10)
    v11["schema_version"] = "1.1"
    assert any("provenance" in e for e in validate_contract(v11))

    # ...and 1.1 with a proper provenance is valid.
    v11["provenance"] = dict(PROV)
    assert validate_contract(v11) == []

    # empty source in 1.1 is invalid
    v11["provenance"] = {"source": "  "}
    assert any("provenance.source" in e for e in validate_contract(v11))


def test_movements_10_without_provenance_valid():
    mov10 = _movements_payload()
    mov10["schema_version"] = "1.0"
    assert validate_contract(mov10) == []


# ---------------------------------------------------------------- conversion + PII

def test_snapshot_to_contract_adds_version_and_provenance():
    contract = snapshot_to_contract(_snapshot_payload(), PROV)
    assert contract["schema_version"] == "1.1"
    assert contract["provenance"] == PROV
    assert contract["by_level"] == {"Top management": 6, "Unskilled": 46}
    assert validate_contract(contract) == []


def test_movements_to_contract_computes_missing_closing_implied():
    row = _movement_row()
    del row["closing_implied"]
    payload = _movements_payload(rows=[row])
    del payload["opening_by_level"], payload["closing_by_level"], payload["periods"]
    contract = movements_to_contract(payload, PROV)
    assert contract["rows"][0]["closing_implied"] == 101
    assert contract["opening_by_level"] == {"Skilled technical": 100}
    assert contract["closing_by_level"] == {"Skilled technical": 101}
    assert contract["periods"] == ["2026-01"]
    assert validate_contract(contract) == []
    # input not mutated
    assert "closing_implied" not in payload["rows"][0]


@pytest.mark.parametrize("bad", [
    {"name": "Ada Lovelace"},
    {"email": "ada@example.com"},
    {"id_number": "8001015009087"},
    {"phone": "0123456789"},
    {"full_name": "Ada"},
    {"contact": {"Phone_Number": "0123"}},
    {"rows": [{"occupational_level": "Unskilled", "employee_email": "a@b.c"}]},
])
def test_pii_keys_rejected_in_snapshot_to_contract(bad):
    payload = _snapshot_payload()
    payload.update(bad)
    with pytest.raises(ValueError, match="PII"):
        snapshot_to_contract(payload, PROV)


def test_pii_keys_rejected_in_movements_to_contract():
    payload = _movements_payload(rows=[{**_movement_row(), "name": "Ada"}])
    with pytest.raises(ValueError, match="PII"):
        movements_to_contract(payload, PROV)


def test_pii_key_in_provenance_rejected():
    with pytest.raises(ValueError, match="PII"):
        snapshot_to_contract(_snapshot_payload(), {"source": "x", "email": "a@b.c"})


# ---------------------------------------------------------------- compatibility

@pytest.mark.parametrize("old,new,expected", [
    ("1.0", "1.1", True),
    ("1.1", "1.0", True),
    ("1.0", "1.0", True),
    ("1.1", "1.1", True),
    ("1.1", "2.0", False),
    ("0.9", "1.1", False),
    ("2.0", "3.0", False),
    ("1.2", "1.1", False),
    ("banana", "1.1", False),
    ("1.1", "", False),
    (None, "1.1", False),
    ("1.1", None, False),
])
def test_compatibility_matrix(old, new, expected):
    result = compatibility(old, new)
    assert set(result) == {"compatible", "breaking_changes"}
    assert result["compatible"] is expected
    if expected:
        assert result["breaking_changes"] == []
    else:
        assert result["breaking_changes"]


# ---------------------------------------------------------------- aggregates

def test_recruitment_pipeline_aggregate_hand_case_share_0_6():
    payload = _movements_payload(rows=[
        _movement_row(promotions_in=6, hires=4, closing_implied=107),
        _movement_row(period="2026-02", promotions_in=0, hires=0,
                      closing_implied=93),
    ])
    agg = recruitment_pipeline_aggregate(payload)
    bucket = agg["by_level"]["Skilled technical"]
    assert bucket["promotions_in"] == 6
    assert bucket["hires"] == 4
    assert bucket["internal_fill_share"] == pytest.approx(0.6)


def test_recruitment_pipeline_aggregate_zero_denominator_is_none():
    payload = _movements_payload(rows=[
        _movement_row(promotions_in=0, hires=0),
    ])
    agg = recruitment_pipeline_aggregate(payload)
    assert agg["by_level"]["Skilled technical"]["internal_fill_share"] is None
    assert recruitment_pipeline_aggregate({}) == {"by_level": {}}
    assert recruitment_pipeline_aggregate(None) == {"by_level": {}}


def test_recruitment_pipeline_aggregate_on_fixture():
    agg = recruitment_pipeline_aggregate(load_fixture("movements"))
    assert agg["by_level"]["Semi-skilled"]["promotions_in"] == 4  # 2 + 2
    assert agg["by_level"]["Semi-skilled"]["hires"] == 11  # 6 + 5
    assert agg["by_level"]["Semi-skilled"]["internal_fill_share"] == \
        pytest.approx(4 / 15)
    assert list(agg["by_level"]) == OCCUPATIONAL_LEVELS


def test_vacancy_summary_none_safety_without_movements():
    summary = vacancy_turnover_summary(_snapshot_payload())
    assert summary["total_headcount"] == 52
    assert summary["turnover_rate"] is None
    assert summary["vacancy_proxy"] is None

    empty = vacancy_turnover_summary(_snapshot_payload(), {"rows": []})
    assert empty["turnover_rate"] is None
    assert empty["vacancy_proxy"] is None

    bare = vacancy_turnover_summary({})
    assert bare == {"total_headcount": None, "turnover_rate": None,
                    "vacancy_proxy": None}


def test_vacancy_summary_with_movements_pooled_turnover():
    summary = vacancy_turnover_summary(
        load_fixture("snapshot"), load_fixture("movements"))
    assert summary["total_headcount"] == 352
    # pooled exits 19+21=40, pooled opening 352+351=703
    assert summary["turnover_rate"] == pytest.approx(40 / 703)
    proxy = summary["vacancy_proxy"]
    assert proxy["method"] == "flow-proxy-not-vacancy-count"
    assert proxy["vacancy_estimate"] is None
    assert proxy["opening"] == 703
    assert proxy["closing_implied_total"] == 699
    assert proxy["net_change"] == -4
    assert proxy["exits"] == 40
    assert proxy["hires"] == 36
    assert proxy["external_hire_share"] == pytest.approx(36 / (36 + 19))


def test_vacancy_summary_zero_opening_is_none_not_zero():
    payload = _movements_payload(rows=[
        _movement_row(opening=0, voluntary_exits=0, involuntary_exits=0,
                      retirements=0, promotions_in=0, promotions_out=0,
                      hires=0, closing_implied=0),
    ])
    summary = vacancy_turnover_summary(_snapshot_payload(), payload)
    assert summary["turnover_rate"] is None


# ---------------------------------------------------------------- synthetic + dataclasses

def test_synthetic_hospitality_snapshot_converts_and_sums_352():
    demo = hospitality_demo()
    payload = {
        "kind": "workforce_snapshot",
        "by_level": dict(demo["opening_by_level"]),
        "by_department": {},
        "total_headcount": sum(demo["opening_by_level"].values()),
        "row_count": len(demo["opening_by_level"]),
    }
    contract = snapshot_to_contract(payload, PROV)
    assert sum(contract["by_level"].values()) == 352
    assert contract["total_headcount"] == 352
    assert validate_contract(contract) == []


def test_dataclass_round_trips_validate_clean():
    snap_contract = snapshot_to_contract(_snapshot_payload(), PROV)
    snap = WorkforceSnapshotV1.from_dict(snap_contract)
    assert snap.to_dict() == snap_contract
    assert validate_contract(snap.to_dict()) == []

    mov_contract = movements_to_contract(_movements_payload(), PROV)
    mov = WorkforceMovementsV1.from_dict(mov_contract)
    assert mov.to_dict()["rows"][0]["closing_implied"] == 101
    assert validate_contract(mov.to_dict()) == []

    scen = ScenarioEnvelope.from_dict(load_fixture("scenario"))
    assert validate_contract(scen.to_dict()) == []
    assert scen.name.startswith("Synthetic hospitality")


def test_dataclasses_are_frozen():
    snap = WorkforceSnapshotV1.from_dict(
        snapshot_to_contract(_snapshot_payload(), PROV))
    with pytest.raises(Exception):
        snap.by_level = {}


def test_scenario_envelope_validation_of_periods():
    scen = copy.deepcopy(load_fixture("scenario"))
    scen["periods"][0]["hires_by_level"]["Wizard"] = 1
    assert any("unknown occupational level" in e
               for e in validate_contract(scen))

    scen = copy.deepcopy(load_fixture("scenario"))
    scen["periods"][0]["voluntary_turnover_rate"] = -0.1
    assert any("voluntary_turnover_rate" in e
               for e in validate_contract(scen))
