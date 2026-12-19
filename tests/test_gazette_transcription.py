"""Compare every packaged sector target to the local Gazette table by key."""
import json
import re
from decimal import Decimal
from pathlib import Path


def test_sector_targets_match_gazette_columns_and_rows():
    root = Path(__file__).resolve().parents[1] / "regulatory_packages"
    text = (root / "sources/52514gon6124.txt").read_text(encoding="utf-8")
    tables = text.split("5-YEAR SECTORAL NUMERICAL TARGETS")[1:]
    assert len(tables) == 5
    expected = {}
    for table in tables:
        header, body = table.split("DESCRIPTION GENDER", 1)
        sectors = re.split(r"\d+\. ", " ".join(header.split()))[1:]
        rows = body.split("===== PDF PAGE")[0].splitlines()[1:]
        level = []
        for row in rows:
            if "%" not in row:
                level.extend(row.split())
                continue
            label, *values = row.split()
            if label == "Disability":
                level = [label, *values[:1]]
                assert values[1] == "All"
                group = "Persons with disabilities — All"
                values = values[2:]
            else:
                assert label in {"Male", "Female", "Total"}
                group = "Designated groups — " + label
            for sector, value in zip(sectors, values, strict=True):
                key = sector.strip(), " ".join(level).upper(), group
                assert key not in expected and value.endswith("%")
                expected[key] = Decimal(value[:-1])
            if label in {"Total", "Disability"}:
                level.clear()
    package = json.loads((root / "za-ee-sectoral-targets-2025.json").read_text(encoding="utf-8"),
                         parse_float=Decimal)
    actual = {(r["sector"].upper(), r["occupational_level"].upper(), r["group"]): r["target_percent"]
              for r in package["targets"]}
    assert len(expected) == len(package["targets"]) == 234
    assert actual == expected
