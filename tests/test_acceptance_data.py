"""Storage acceptance using only temporary synthetic data."""
import pytest
from equity_insights.dataio.importers import import_dataset, get_dataset, preview_import
from equity_insights.dataio.templates import movements_template_csv
from equity_insights.evidence.store import EvidenceStore, EvidenceItem, REASONABLE_GROUND_CATEGORIES

HEADER = movements_template_csv().splitlines()[0] + "\n"
ROWS = HEADER + "2026-02,Unskilled,11,1,0,0,0,0,3\n2026-01,Unskilled,10,1,0,0,0,0,2\n"


def test_movement_snapshots_and_duplicate_rollback(tmp_path):
    path = tmp_path / "movements.db"
    data = import_dataset(ROWS, "series", "workforce_movements", db_path=path).payload
    assert data["opening_by_level"] == {"Unskilled": 10}
    assert data["closing_by_level"] == {"Unskilled": 13}
    assert data["total_headcount"] == 13
    with pytest.raises(ValueError):
        import_dataset(ROWS.replace(",3\n", ",5\n"), "series", "workforce_movements", db_path=path)
    assert get_dataset("series", db_path=path)["payload"] == data


@pytest.mark.parametrize("period", ["2025-02-29", "2026-13"])
def test_invalid_calendar_period(period):
    result = preview_import(ROWS.replace("2026-01", period), "workforce_movements")
    assert any(i.column == "period" and i.severity == "error" for i in result.issues)


def test_invalid_due_date_never_written(tmp_path):
    store = EvidenceStore(tmp_path / "test.db")
    item = EvidenceItem(title="Test", category=next(iter(REASONABLE_GROUND_CATEGORIES)), review_due="2026-02-29")
    with pytest.raises(ValueError):
        store.add_item(item)
    assert store.list_items() == []
    store.close()


def test_export_matches_saved_dataset(client):
    body = {"csv_text": ROWS, "name": "series", "kind": "movements"}
    assert client.post("/api/data/import", json=body).json()["committed"]
    r = client.get("/api/data/datasets/series/export")
    assert r.status_code == 200
    assert r.json()["total_headcount"] == 13
    assert r.json()["schema_version"]
    assert "attachment" in r.headers["Content-Disposition"]


@pytest.mark.parametrize("row", [{"by_level": {"A": True}}, {"by_level": {"A": -1}},
                                 {"by_level": {"A": 2}, "total_headcount": 3}, {}])
def test_inconsistent_comparison_refused(row):
    from equity_insights.dataio.importers import compare_datasets
    with pytest.raises(ValueError):
        compare_datasets(row, {"by_level": {"A": 1}})
