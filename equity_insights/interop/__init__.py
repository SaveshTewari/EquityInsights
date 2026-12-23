"""Equity Insights interoperability contracts (v1.1, superset of dataio v1.0).

``1.0`` payloads remain valid: provenance is optional under 1.0 and
required (non-empty ``source``) under 1.1. See
``equity_insights.interop.contracts`` for the full specification.
"""

from equity_insights.interop.contracts import (
    CONTRACT_VERSION,
    KNOWN_KINDS,
    SUPPORTED_VERSIONS,
    LevelClassification,
    MovementRowV1,
    Provenance,
    ScenarioEnvelope,
    WorkforceMovementsV1,
    WorkforceSnapshotV1,
    compatibility,
    movements_to_contract,
    recruitment_pipeline_aggregate,
    snapshot_to_contract,
    vacancy_turnover_summary,
    validate_contract,
)
from equity_insights.interop.fixtures import AVAILABLE_FIXTURES, load_fixture
from equity_insights.interop.validate import validate_all_fixtures, validate_file

__all__ = [
    "CONTRACT_VERSION",
    "KNOWN_KINDS",
    "SUPPORTED_VERSIONS",
    "LevelClassification",
    "Provenance",
    "MovementRowV1",
    "WorkforceSnapshotV1",
    "WorkforceMovementsV1",
    "ScenarioEnvelope",
    "snapshot_to_contract",
    "movements_to_contract",
    "validate_contract",
    "compatibility",
    "recruitment_pipeline_aggregate",
    "vacancy_turnover_summary",
    "AVAILABLE_FIXTURES",
    "load_fixture",
    "validate_file",
    "validate_all_fixtures",
]
