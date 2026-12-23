"""Workforce data I/O: CSV templates, validated import, JSON export.

Aggregate-only datasets (no personally identifiable information):
workforce snapshots by occupational level/department and workforce
movement flows per period. See ``equity_insights.dataio.importers`` for
validation conventions and ``equity_insights.dataio.contracts`` for the
read-only JSON integration contract shared with future tools.
"""

from .contracts import (
    EXPORT_SCHEMA_VERSION,
    INTEGRATION_CONTRACT,
    map_levels,
    parse_column_mapping,
)
from .importers import (
    ImportIssue,
    ImportReport,
    compare_datasets,
    export_dataset_json,
    get_dataset,
    import_dataset,
    list_datasets,
    preview_import,
)
from .templates import (
    TEMPLATE_VERSION,
    movements_template_csv,
    workforce_template_csv,
)

__all__ = [
    "EXPORT_SCHEMA_VERSION",
    "INTEGRATION_CONTRACT",
    "TEMPLATE_VERSION",
    "ImportIssue",
    "ImportReport",
    "compare_datasets",
    "export_dataset_json",
    "get_dataset",
    "import_dataset",
    "list_datasets",
    "map_levels",
    "movements_template_csv",
    "parse_column_mapping",
    "preview_import",
    "workforce_template_csv",
]
