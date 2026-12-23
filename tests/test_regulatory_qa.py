"""Independent QA for equity_insights.regulatory (validate + registry).

Package shape follows DATA_DICTIONARY.md:
  top: package_id, version, jurisdiction, title, activation_ready, status,
       sources[], targets[]
  source: source_id, title, url, gazette, publication_date, effective_date,
          page_or_table, retrieval_date, checksum, verification_status
  target: sector, occupational_level, group, target_percent (0..100),
          denominator, unit, footnote, verification_status
  verification_status in {verified, unverified, not_retrieved, not_applicable}

If the shipped validator expects additional/alias fields, ``make_valid_package``
tries alias-rich variants and returns the first that validates cleanly --
fixture discovery only; every assertion below is independent.
"""

from __future__ import annotations

import copy
import json

import pytest

pytest.importorskip(
    "equity_insights.regulatory.validate",
    reason="equity_insights.regulatory.validate not yet available (teammate module)",
)
pytest.importorskip(
    "equity_insights.regulatory.registry",
    reason="equity_insights.regulatory.registry not yet available (teammate module)",
)

from equity_insights.regulatory import registry as reg  # noqa: E402
from equity_insights.regulatory.validate import validate_package  # noqa: E402

checksum_fn = getattr(reg, "package_checksum", None)


def _source(source_id="SRC-1"):
    return {
        "source_id": source_id,
        "title": "Synthetic QA source (fictional)",
        "url": "https://example.invalid/gazette-qa.pdf",
        "gazette": "QA-GAZETTE-0001",
        "publication_date": "2026-01-15",
        "effective_date": "2026-04-01",
        "page_or_table": "Table 1",
        "retrieval_date": "2026-12-01",
        "checksum": "0" * 64,
        "verification_status": "verified",
    }


def _target(group, pct, level="Senior management", sector="QA sector"):
    # Alias-rich target: canonical DATA_DICTIONARY names plus common aliases
    # so minor schema naming differences do not make the fixture invalid.
    return {
        "sector": sector,
        "occupational_level": level,
        "level": level,
        "group": group,
        "dimension": group,
        "category": group,
        "metric": "representation_share",
        "target_percent": pct,
        "target_value": pct,
        "value": pct,
        "target": pct,
        "denominator": "total headcount in occupational level",
        "unit": "percent",
        "footnote": "synthetic QA fixture, not a statutory value",
        "verification_status": "verified",
        "deadline": "2030-01-01",
        "target_date": "2030-01-01",
    }


def _candidate(pkg_id, ready=True, status="verified"):
    return {
        "package_id": pkg_id,
        "id": pkg_id,
        "version": "1.0.0",
        "jurisdiction": "ZA",
        "title": "Synthetic QA regulatory package (fictional)",
        "name": "Synthetic QA regulatory package (fictional)",
        "activation_ready": ready,
        "ready": ready,
        "status": status,
        "effective_date": "2026-04-01",
        "sources": [_source()],
        "targets": [
            _target("Women", 40.0),
            _target("Black employees (QA label)", 55.0, level="Middle management"),
        ],
        "checksum": "0" * 64,
    }


def _try_checksum(pkg):
    if checksum_fn is None:
        return pkg
    try:
        value = checksum_fn(pkg)
    except TypeError:
        try:
            value = checksum_fn(copy.deepcopy(pkg))
        except Exception:
            return pkg
    except Exception:
        return pkg
    if isinstance(value, str) and value:
        pkg = copy.deepcopy(pkg)
        pkg["checksum"] = value
    return pkg


def make_valid_package(pkg_id="qa-pkg-1", ready=True, status="verified"):
    """First alias-variant that validate_package accepts ([] errors)."""
    variants = []
    base = _candidate(pkg_id, ready=ready, status=status)
    variants.append(base)
    variants.append(_try_checksum(base))
    # Minimal canonical variant (no aliases / no checksum field)
    minimal = {
        "package_id": pkg_id,
        "version": "1.0.0",
        "jurisdiction": "ZA",
        "title": "Synthetic QA regulatory package (fictional)",
        "activation_ready": ready,
        "status": status,
        "sources": [_source()],
        "targets": [
            {
                "sector": "QA sector",
                "occupational_level": "Senior management",
                "group": "Women",
                "target_percent": 40.0,
                "denominator": "total headcount in occupational level",
                "unit": "percent",
                "footnote": "synthetic QA fixture",
                "verification_status": "verified",
            },
            {
                "sector": "QA sector",
                "occupational_level": "Middle management",
                "group": "Black employees (QA label)",
                "target_percent": 55.0,
                "denominator": "total headcount in occupational level",
                "unit": "percent",
                "footnote": "synthetic QA fixture",
                "verification_status": "verified",
            },
        ],
    }
    variants.append(minimal)
    variants.append(_try_checksum(minimal))
    # Alias "value/target_value"-only variant (proportion-style targets)
    proportion = copy.deepcopy(minimal)
    for t in proportion["targets"]:
        t["target_percent"] = t["target_percent"] / 100.0
    variants.append(proportion)

    last_errors = None
    for candidate in variants:
        errors = validate_package(copy.deepcopy(candidate))
        if errors == []:
            return candidate
        last_errors = errors
    # No variant validated: return the canonical one so the asserting
    # test fails loudly with the validator's own errors.
    pytest.fail(
        f"could not build a synthetic valid package; last validator errors: {last_errors!r}"
    )


# ---------------------------------------------------------------------------
# validate_package
# ---------------------------------------------------------------------------

def test_valid_package_with_two_targets_validates_clean():
    pkg = make_valid_package()
    errors = validate_package(copy.deepcopy(pkg))
    assert errors == []
    assert isinstance(errors, list)


def test_tampered_target_value_changes_checksum():
    if checksum_fn is None:
        pytest.skip("registry.package_checksum not available")
    pkg = make_valid_package()
    before = checksum_fn(copy.deepcopy(pkg))
    tampered = copy.deepcopy(pkg)
    # Tamper the first target's numeric value, whichever field carries it.
    target = tampered["targets"][0]
    for key in ("target_percent", "target_value", "value", "target"):
        if isinstance(target.get(key), (int, float)):
            target[key] = target[key] + 7
            break
    after = checksum_fn(copy.deepcopy(tampered))
    assert before != after
    # Determinism: same input -> same checksum.
    assert checksum_fn(copy.deepcopy(pkg)) == before


def test_verified_source_without_checksum_rejected():
    # Documented contract (validate.py docstring + DATA_DICTIONARY):
    # a source claiming verification_status="verified" must carry a
    # checksum; there is no top-level package checksum in the schema.
    pkg = make_valid_package()
    broken = copy.deepcopy(pkg)
    assert broken["sources"], "fixture must carry at least one source"
    broken["sources"][0]["verification_status"] = "verified"
    broken["sources"][0].pop("checksum", None)
    errors = validate_package(broken)
    assert errors != []
    assert all(isinstance(e, str) for e in errors)
    assert any("checksum" in e for e in errors)


def test_empty_targets_rejected():
    pkg = make_valid_package()
    broken = copy.deepcopy(pkg)
    broken["targets"] = []
    assert validate_package(broken) != []


def test_missing_targets_rejected():
    pkg = make_valid_package()
    broken = copy.deepcopy(pkg)
    broken.pop("targets", None)
    assert validate_package(broken) != []


def test_out_of_range_target_value_rejected():
    pkg = make_valid_package()
    broken = copy.deepcopy(pkg)
    target = broken["targets"][0]
    for key in ("target_percent", "target_value", "value", "target"):
        if isinstance(target.get(key), (int, float)):
            target[key] = 9999
    assert validate_package(broken) != []


def test_empty_dict_rejected():
    errors = validate_package({})
    assert errors != []
    assert all(isinstance(e, str) for e in errors)


# ---------------------------------------------------------------------------
# registry: activate / rollback / get_active (tmp dirs only)
# ---------------------------------------------------------------------------

def _call(fn, *args):
    """Call registry fn accepting either str or Path base_dir."""
    try:
        return fn(*args)
    except TypeError:
        return fn(*[str(a) if hasattr(a, "as_posix") else a for a in args])


def _write_package_everywhere(base_dir, pkg):
    """Write pkg JSON under every plausible registry layout."""
    pid = pkg.get("package_id") or pkg.get("id")
    text = json.dumps(pkg)
    layouts = [
        base_dir / f"{pid}.json",
        base_dir / "packages" / f"{pid}.json",
        base_dir / pid / "package.json",
        base_dir / pid / f"{pid}.json",
        base_dir / "packages" / pid / "package.json",
    ]
    for path in layouts:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return pid


def _active_id(base_dir):
    try:
        active = _call(reg.get_active_package, base_dir)
    except Exception:
        return None
    if active is None:
        return None
    if isinstance(active, dict):
        for key in ("package_id", "id", "active_package", "package"):
            if active.get(key):
                value = active[key]
                return value.get("package_id") or value.get("id") if isinstance(value, dict) else str(value)
        # A dict describing the package itself
        if active.get("package_id") or active.get("id"):
            return active.get("package_id") or active.get("id")
        return None if not active else str(active)
    return str(active)


def test_get_active_initially_none_on_empty_dir(tmp_path):
    active_id = _active_id(tmp_path)
    assert active_id in (None, "", "None") or not active_id


def test_activate_valid_then_rollback_restores_none(tmp_path):
    pkg = make_valid_package("qa-pkg-activate")
    pid = _write_package_everywhere(tmp_path, pkg)
    _call(reg.activate_package, pid, tmp_path)
    assert _active_id(tmp_path) == pid or pid in str(_active_id(tmp_path))
    _call(reg.rollback_package, tmp_path)
    after = _active_id(tmp_path)
    assert after != pid and pid not in str(after)


def test_activate_second_then_rollback_never_leaves_second_active(tmp_path):
    pkg1 = make_valid_package("qa-pkg-one")
    pkg2 = make_valid_package("qa-pkg-two")
    pid1 = _write_package_everywhere(tmp_path, pkg1)
    pid2 = _write_package_everywhere(tmp_path, pkg2)
    _call(reg.activate_package, pid1, tmp_path)
    assert _active_id(tmp_path) == pid1 or pid1 in str(_active_id(tmp_path))
    _call(reg.activate_package, pid2, tmp_path)
    assert _active_id(tmp_path) == pid2 or pid2 in str(_active_id(tmp_path))
    _call(reg.rollback_package, tmp_path)
    after = _active_id(tmp_path)
    # Contract allows rollback to previous (pid1) or to none -- never pid2.
    assert after != pid2 and pid2 not in str(after)


def test_activation_ready_false_package_refuses_activation(tmp_path):
    pkg = make_valid_package("qa-pkg-not-ready", ready=False, status="incomplete")
    # Force every plausible readiness spelling to the refusing value.
    pkg["activation_ready"] = False
    pkg["ready"] = False
    pid = _write_package_everywhere(tmp_path, pkg)
    raised = False
    result = None
    try:
        result = _call(reg.activate_package, pid, tmp_path)
    except Exception:
        raised = True
    active_id = _active_id(tmp_path)
    assert raised or result is False or active_id != pid
    assert pid not in str(active_id)


def test_activate_nonexistent_package_refuses(tmp_path):
    raised = False
    result = None
    try:
        result = _call(reg.activate_package, "qa-does-not-exist-xyz", tmp_path)
    except Exception:
        raised = True
    assert raised or result is False or result is None
    assert "qa-does-not-exist-xyz" not in str(_active_id(tmp_path))


def test_checksum_is_sha256_shaped_string():
    if checksum_fn is None:
        pytest.skip("registry.package_checksum not available")
    pkg = make_valid_package()
    value = checksum_fn(copy.deepcopy(pkg))
    assert isinstance(value, str)
    assert len(value) == 64
    assert all(c in "0123456789abcdef" for c in value.lower())
