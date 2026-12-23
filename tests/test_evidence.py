"""Tests for equity_insights.evidence (EvidenceStore) — tmp_path DBs only."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import pytest

from equity_insights.evidence import (
    DISCLAIMER,
    REASONABLE_GROUND_CATEGORIES,
    STATUSES,
    EvidenceItem,
    EvidenceStore,
)

EXPECTED_CATEGORIES = [
    "recruitment_constraints",
    "promotion_limitations",
    "economic_conditions",
    "insufficient_workforce_movement",
    "training_capacity",
    "retirement_wave",
    "operational_requirements",
    "skills_shortage",
    "other_documented",
]

EXPECTED_SOURCE_REF = (
    "Gazette 52514 (GoN 6124) cl.3.3 reasonable-grounds context; "
    "human legal assessment required"
)

EXPECTED_DISCLAIMER = (
    "Equity Insights records documented circumstances for qualified human review. "
    "It does not determine that reasonable grounds exist or that an employer "
    "is legally compliant."
)


@pytest.fixture()
def store(tmp_path):
    evidence_store = EvidenceStore(db_path=tmp_path / "evidence.db")
    yield evidence_store
    evidence_store.close()


def make_item(**overrides) -> EvidenceItem:
    fields = {
        "title": "Documented recruitment pool evidence",
        "category": "recruitment_constraints",
        "description": "Applicant-pool figures for the relevant roles.",
    }
    fields.update(overrides)
    return EvidenceItem(**fields)


# ---------------------------------------------------------------------------
# Category grounding
# ---------------------------------------------------------------------------


def test_categories_exact_keys_and_source_refs():
    assert list(REASONABLE_GROUND_CATEGORIES) == EXPECTED_CATEGORIES
    assert len(REASONABLE_GROUND_CATEGORIES) == 9
    labels = set()
    for entry in REASONABLE_GROUND_CATEGORIES.values():
        assert set(entry) == {"label", "description", "source_ref"}
        assert entry["label"].strip()
        assert entry["description"].strip()
        assert entry["source_ref"] == EXPECTED_SOURCE_REF
        labels.add(entry["label"])
    assert len(labels) == 9


def test_statuses_and_disclaimer_exact():
    assert STATUSES == [
        "draft",
        "in_review",
        "accepted_by_management",
        "rejected",
        "expired",
    ]
    assert DISCLAIMER == EXPECTED_DISCLAIMER


# ---------------------------------------------------------------------------
# Add / list / filter / get
# ---------------------------------------------------------------------------


def test_add_and_get_roundtrip(store):
    saved = store.add_item(
        make_item(
            source_ref="Internal HR report 2026-03",
            scenario_name="baseline-2026",
            review_due="2026-07-01",
        )
    )
    assert saved.id is not None
    assert saved.created_at and saved.updated_at
    # Timestamps are ISO8601 UTC.
    assert datetime.fromisoformat(saved.created_at).tzinfo is not None

    fetched = store.get_item(saved.id)
    assert fetched == saved
    assert fetched.title == "Documented recruitment pool evidence"
    assert fetched.category == "recruitment_constraints"
    assert fetched.description == "Applicant-pool figures for the relevant roles."
    assert fetched.source_ref == "Internal HR report 2026-03"
    assert fetched.scenario_name == "baseline-2026"
    assert fetched.status == "draft"
    assert fetched.review_due == "2026-07-01"


def test_get_item_missing_returns_none(store):
    assert store.get_item(9999) is None


def test_list_items_and_filters(store):
    first = store.add_item(make_item(title="First"))
    second = store.add_item(
        make_item(
            title="Second",
            category="skills_shortage",
            status="in_review",
        )
    )
    third = store.add_item(make_item(title="Third", category="skills_shortage"))

    assert [i.id for i in store.list_items()] == [first.id, second.id, third.id]
    assert [i.id for i in store.list_items(status="draft")] == [first.id, third.id]
    assert [i.id for i in store.list_items(status="in_review")] == [second.id]
    assert [i.id for i in store.list_items(category="skills_shortage")] == [
        second.id,
        third.id,
    ]
    assert [
        i.id
        for i in store.list_items(status="draft", category="skills_shortage")
    ] == [third.id]
    assert store.list_items(status="rejected") == []


@pytest.mark.parametrize(
    "overrides, match",
    [
        ({"category": "not_a_category"}, "category"),
        ({"category": ""}, "category"),
        ({"status": "pending"}, "status"),
        ({"status": ""}, "status"),
        ({"title": ""}, "title"),
        ({"title": "   "}, "title"),
    ],
)
def test_add_item_validation(store, overrides, match):
    with pytest.raises(ValueError, match=match):
        store.add_item(make_item(**overrides))
    # Nothing was stored and no audit trail was created for the failure.
    assert store.list_items() == []
    assert store.export_report()["audit_trail_count"] == 0


# ---------------------------------------------------------------------------
# Status updates, notes, audit order
# ---------------------------------------------------------------------------


def test_update_status_and_audit_order(store):
    saved = store.add_item(make_item())

    updated = store.update_status(saved.id, "in_review", author_role="hr_manager")
    assert updated.status == "in_review"
    assert updated.updated_at >= saved.updated_at
    assert store.get_item(saved.id).status == "in_review"

    note = store.add_note(saved.id, "Awaiting legal review.", "hr_manager")
    store.add_note(saved.id, "Chased reviewer.", "hr_manager")
    assert note["item_id"] == saved.id
    assert note["note"] == "Awaiting legal review."
    assert note["author_role"] == "hr_manager"
    assert note["created_at"]

    audit = store.audit_for(saved.id)
    assert [entry["action"] for entry in audit] == [
        "created",
        "status_changed",
        "note",
        "note",
    ]
    assert [entry["id"] for entry in audit] == sorted(e["id"] for e in audit)
    assert "recruitment_constraints" in audit[0]["detail"]
    assert "draft -> in_review" in audit[1]["detail"]
    assert "hr_manager" in audit[1]["detail"]
    assert all(entry["item_id"] == saved.id for entry in audit)
    assert all(entry["created_at"] for entry in audit)


def test_update_status_unknown_id_and_status(store):
    saved = store.add_item(make_item())
    with pytest.raises(ValueError, match="not found"):
        store.update_status(9999, "in_review")
    with pytest.raises(ValueError, match="status"):
        store.update_status(saved.id, "bogus_status")
    # Failed updates changed nothing.
    assert store.get_item(saved.id).status == "draft"
    assert [e["action"] for e in store.audit_for(saved.id)] == ["created"]


def test_notes_order_unknown_item_and_empty_note(store):
    saved = store.add_item(make_item())
    store.add_note(saved.id, "First note.", "reviewer")
    store.add_note(saved.id, "Second note.", "manager")

    notes = store.notes_for(saved.id)
    assert [n["note"] for n in notes] == ["First note.", "Second note."]
    assert [n["author_role"] for n in notes] == ["reviewer", "manager"]
    assert [n["id"] for n in notes] == sorted(n["id"] for n in notes)
    assert set(notes[0]) == {"id", "item_id", "note", "author_role", "created_at"}

    assert store.notes_for(9999) == []
    assert store.audit_for(9999) == []
    with pytest.raises(ValueError, match="not found"):
        store.add_note(9999, "Orphan note.", "reviewer")
    with pytest.raises(ValueError, match="note"):
        store.add_note(saved.id, "   ", "reviewer")


# ---------------------------------------------------------------------------
# Completeness (hand-checked counts) and expiry
# ---------------------------------------------------------------------------


def _seed_completeness_dataset(store) -> None:
    """Seven items; see test_completeness_hand_checked for the arithmetic."""
    store.add_item(
        make_item(title="A", review_due="2026-06-01")  # draft, overdue
    )
    store.add_item(
        make_item(
            title="B",
            category="promotion_limitations",
            status="in_review",
            review_due="2026-06-14",  # overdue
        )
    )
    store.add_item(
        make_item(title="C", review_due="2026-06-15")  # draft, due today: not overdue
    )
    store.add_item(
        make_item(
            title="D",
            category="economic_conditions",
            status="accepted_by_management",
            review_due="2026-01-01",  # past due but accepted: not overdue
        )
    )
    store.add_item(
        make_item(
            title="E",
            category="skills_shortage",
            status="rejected",
            review_due="2026-01-01",  # past due but rejected: not overdue
        )
    )
    store.add_item(
        make_item(title="F", category="skills_shortage")  # draft, no due date
    )
    store.add_item(
        make_item(
            title="G",
            category="other_documented",
            status="expired",
            review_due="2026-01-01",
        )
    )


def test_completeness_hand_checked(store):
    _seed_completeness_dataset(store)
    comp = store.completeness("2026-06-15")

    assert comp["total"] == 7
    assert comp["by_status"] == {
        "draft": 3,
        "in_review": 1,
        "accepted_by_management": 1,
        "rejected": 1,
        "expired": 1,
    }
    assert comp["by_category"] == {
        "recruitment_constraints": 2,
        "promotion_limitations": 1,
        "economic_conditions": 1,
        "insufficient_workforce_movement": 0,
        "training_capacity": 0,
        "retirement_wave": 0,
        "operational_requirements": 0,
        "skills_shortage": 2,
        "other_documented": 1,
    }
    # A (draft, due 06-01) and B (in_review, due 06-14) only.
    assert comp["overdue_review"] == 2
    assert comp["expired_count"] == 1
    # 5 distinct categories represented out of 9.
    assert comp["coverage_ratio"] == pytest.approx(5 / 9)


def test_completeness_empty_store(store):
    comp = store.completeness("2026-06-15")
    assert comp["total"] == 0
    assert comp["overdue_review"] == 0
    assert comp["expired_count"] == 0
    assert comp["coverage_ratio"] == 0.0
    assert comp["by_status"] == {status: 0 for status in STATUSES}
    assert set(comp["by_category"]) == set(EXPECTED_CATEGORIES)
    assert all(count == 0 for count in comp["by_category"].values())


def test_expire_overdue_only_eligible(store):
    today = "2026-06-15"
    draft_past = store.add_item(make_item(title="A", review_due="2026-06-01"))
    review_past = store.add_item(
        make_item(title="B", status="in_review", review_due="2026-06-14")
    )
    accepted_past = store.add_item(
        make_item(
            title="C", status="accepted_by_management", review_due="2026-01-01"
        )
    )
    rejected_past = store.add_item(
        make_item(title="D", status="rejected", review_due="2026-01-01")
    )
    draft_today = store.add_item(make_item(title="E", review_due=today))
    draft_future = store.add_item(make_item(title="F", review_due="2026-12-31"))
    draft_no_due = store.add_item(make_item(title="G"))
    already_expired = store.add_item(
        make_item(title="H", status="expired", review_due="2026-01-01")
    )

    # Completeness/reporting must not expire anything implicitly.
    assert store.completeness(today)["overdue_review"] == 2
    assert store.get_item(draft_past.id).status == "draft"

    assert store.expire_overdue(today) == 2
    assert store.get_item(draft_past.id).status == "expired"
    assert store.get_item(review_past.id).status == "expired"
    assert store.get_item(accepted_past.id).status == "accepted_by_management"
    assert store.get_item(rejected_past.id).status == "rejected"
    assert store.get_item(draft_today.id).status == "draft"
    assert store.get_item(draft_future.id).status == "draft"
    assert store.get_item(draft_no_due.id).status == "draft"
    assert store.get_item(already_expired.id).status == "expired"

    # Each transition audited; ineligible items gained no audit entry.
    assert [e["action"] for e in store.audit_for(draft_past.id)] == [
        "created",
        "expired",
    ]
    assert "2026-06-01" in store.audit_for(draft_past.id)[-1]["detail"]
    assert [e["action"] for e in store.audit_for(accepted_past.id)] == ["created"]

    # Explicit call is idempotent once nothing eligible remains.
    assert store.expire_overdue(today) == 0


# ---------------------------------------------------------------------------
# Export report
# ---------------------------------------------------------------------------


def test_export_report_disclaimer_and_json_serializable(store):
    saved = store.add_item(make_item(review_due="2026-06-01"))
    store.add_note(saved.id, "Note for report.", "reviewer")
    store.update_status(saved.id, "in_review")

    report = store.export_report(today="2026-06-15")
    assert report["generated_for"] == "human_review"
    assert report["disclaimer"] == EXPECTED_DISCLAIMER
    assert [item["id"] for item in report["items"]] == [saved.id]
    assert set(report["items"][0]) == set(asdict(EvidenceItem()))
    assert report["items"][0]["status"] == "in_review"
    assert report["completeness"]["total"] == 1
    assert report["completeness"]["overdue_review"] == 1
    # created + note + status_changed.
    assert report["audit_trail_count"] == 3

    # JSON round-trip must succeed and preserve the disclaimer.
    decoded = json.loads(json.dumps(report))
    assert decoded["disclaimer"] == EXPECTED_DISCLAIMER
    assert decoded["completeness"]["total"] == 1


# ---------------------------------------------------------------------------
# Construction: conn, default path, schema, persistence
# ---------------------------------------------------------------------------


def test_store_accepts_external_connection():
    conn = sqlite3.connect(":memory:")
    try:
        evidence_store = EvidenceStore(conn=conn)
        saved = evidence_store.add_item(make_item())
        assert evidence_store.get_item(saved.id).title == saved.title
        evidence_store.close()  # must not close a caller-owned connection
        assert conn.execute("SELECT 1").fetchone()[0] == 1
    finally:
        conn.close()


def test_store_default_path_uses_env(tmp_path, monkeypatch):
    db_file = tmp_path / "env-evidence.db"
    monkeypatch.setenv("EQUITY_INSIGHTS_DB", str(db_file))
    evidence_store = EvidenceStore()
    try:
        assert evidence_store.db_path == db_file
        evidence_store.add_item(make_item())
        assert db_file.is_file()
    finally:
        evidence_store.close()


def test_schema_tables_and_columns(tmp_path):
    db_file = tmp_path / "schema.db"
    EvidenceStore(db_path=db_file).close()

    conn = sqlite3.connect(str(db_file))
    try:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert {"evidence_items", "evidence_notes", "evidence_audit"} <= tables

        def columns(table):
            return [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]

        assert columns("evidence_items") == [
            "id",
            "title",
            "category",
            "description",
            "source_ref",
            "scenario_name",
            "status",
            "review_due",
            "created_at",
            "updated_at",
        ]
        assert columns("evidence_notes") == [
            "id",
            "item_id",
            "note",
            "author_role",
            "created_at",
        ]
        assert columns("evidence_audit") == [
            "id",
            "item_id",
            "action",
            "detail",
            "created_at",
        ]
    finally:
        conn.close()


def test_persistence_across_store_instances(tmp_path):
    db_file = tmp_path / "persist.db"
    first = EvidenceStore(db_path=db_file)
    saved = first.add_item(make_item(review_due="2026-06-01"))
    first.add_note(saved.id, "Persisted note.", "reviewer")
    first.update_status(saved.id, "in_review", author_role="reviewer")
    first.close()

    second = EvidenceStore(db_path=db_file)
    try:
        fetched = second.get_item(saved.id)
        assert fetched is not None
        assert fetched.id == saved.id
        assert fetched.status == "in_review"
        assert fetched.review_due == "2026-06-01"
        assert [n["note"] for n in second.notes_for(saved.id)] == ["Persisted note."]
        assert [e["action"] for e in second.audit_for(saved.id)] == [
            "created",
            "note",
            "status_changed",
        ]
        assert second.completeness("2026-06-15")["total"] == 1

        # A second store on the same file keeps assigning fresh ids.
        another = second.add_item(make_item(title="Second item"))
        assert another.id > saved.id
        assert Path(db_file).is_file()
    finally:
        second.close()
