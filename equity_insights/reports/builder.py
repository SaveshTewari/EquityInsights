"""Executive HTML report builders (v0.3.0, Agent 10).

Pure-python HTML string generation: no heavy libraries, no external
assets.  Builders accept the plain JSON dict shapes returned by
``equity_insights.app.main`` endpoints (and, defensively, dataclass/engine
objects), never crash on missing optional fields (they render
``"Not provided"``), and escape every piece of user-supplied text.

Agents 11 owns the HTTP wiring in ``main.py``; see the wiring table in
the Agent 10 delivery report.  Suggested shape::

    workforce_planning_report(forecast_dict, financial_dict_or_None,
                              generated_at=..., opening_label=...)
    build_report("workforce", forecast=..., financial=..., generated_at=...)
"""

from __future__ import annotations

import html
import math
import sys
from dataclasses import asdict, is_dataclass
from typing import Any

from equity_insights.security.disclosure import MIN_GROUP_SIZE

try:  # package-relative (normal case)
    from .templates import (
        EE_DISCLAIMER_FALLBACK,
        EE_DISCLAIMER_SUPPLEMENT,
        EVIDENCE_DISCLAIMER,
        style_tag,
    )
except Exception:  # pragma: no cover - direct module import fallback
    from templates import (  # type: ignore[no-redef]
        EE_DISCLAIMER_FALLBACK,
        EE_DISCLAIMER_SUPPLEMENT,
        EVIDENCE_DISCLAIMER,
        style_tag,
    )

__all__ = [
    "_esc",
    "_fmt",
    "report_header",
    "workforce_planning_report",
    "scenario_comparison_report",
    "ee_planning_report",
    "succession_report",
    "evidence_summary_report",
    "stress_report",
    "forecast_quality_report",
    "methodology_appendix",
    "build_report",
]

_NOT_PROVIDED = "Not provided"

# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _esc(s: Any) -> str:
    """HTML-escape *s* (``None`` -> ``""``)."""
    if s is None:
        return ""
    return html.escape(str(s), quote=True)


def _date_str(value: Any) -> str:
    if value is None:
        return ""
    isoformat = getattr(value, "isoformat", None)
    if callable(isoformat):
        try:
            return str(isoformat())
        except Exception:
            pass
    return str(value).strip()


def _num_or_none(value: Any) -> float | None:
    """Defensive float conversion; ``None`` for missing/non-numeric/non-finite."""
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if not math.isfinite(result):
        return None
    return result


def _fmt(value: Any, decimals: int | None = None) -> str:
    """Format a number with thousands separators.

    Default: up to two decimal places.  Pass
    ``decimals`` to force a precision.  Missing/non-numeric -> ``"Not provided"``.
    """
    number = _num_or_none(value)
    if number is None:
        return _NOT_PROVIDED
    if decimals is None:
        return f"{number:,.2f}".rstrip("0").rstrip(".")
    return f"{number:,.{decimals}f}"


def _pct(value: Any, decimals: int = 1) -> str:
    """Format a share as a percentage (fractions <=1 scaled by 100)."""
    number = _num_or_none(value)
    if number is None:
        return _NOT_PROVIDED
    percent = number * 100.0 if abs(number) <= 1.0 else number
    return f"{percent:,.{decimals}f}%"


def _pct_points(value: Any, decimals: int = 1) -> str:
    """Format a share gap (fraction) as percentage points."""
    number = _num_or_none(value)
    if number is None:
        return _NOT_PROVIDED
    points = number * 100.0 if abs(number) <= 1.0 else number
    return f"{points:,.{decimals}f} pp"


def _to_jsonable(obj: Any) -> Any:
    if obj is None or isinstance(obj, (str, int, bool)):
        return obj
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for key, val in obj.items():
            if isinstance(key, tuple):
                clean_key = "->".join(str(p) for p in key)
            else:
                clean_key = str(key)
            out[clean_key] = _to_jsonable(val)
        return out
    if isinstance(obj, (list, tuple, set, frozenset)):
        return [_to_jsonable(v) for v in obj]
    if is_dataclass(obj) and not isinstance(obj, type):
        try:
            return _to_jsonable(asdict(obj))
        except Exception:
            pass
    model_dump = getattr(obj, "model_dump", None)
    if callable(model_dump):
        try:
            return _to_jsonable(model_dump())
        except Exception:
            pass
    if hasattr(obj, "__dict__"):
        try:
            return _to_jsonable(
                {k: v for k, v in vars(obj).items() if not k.startswith("_")}
            )
        except Exception:
            pass
    return obj


def _to_dict(obj: Any) -> dict:
    """Coerce dicts / dataclasses / engine objects to a plain dict (``{}`` if none)."""
    if obj is None:
        return {}
    if isinstance(obj, dict):
        converted = _to_jsonable(obj)
        return converted if isinstance(converted, dict) else {}
    converted = _to_jsonable(obj)
    return converted if isinstance(converted, dict) else {}


def _get(data: dict, *keys: str, default: Any = None) -> Any:
    for key in keys:
        if isinstance(data, dict) and key in data and data[key] is not None:
            return data[key]
    return default


def _sum_dict_values(value: Any) -> float | None:
    if not isinstance(value, dict) or not value:
        return None
    numbers = [_num_or_none(x) for x in value.values()]
    return None if None in numbers else sum(numbers)


def _table(headers: list[str], rows: list[list[str]], caption: str = "") -> str:
    """Render a table; header text is escaped, cells are trusted (pre-escaped/formatted)."""
    parts = ["<table>"]
    if caption:
        parts.append(f"<caption>{_esc(caption)}</caption>")
    parts.append("<thead><tr>")
    for header in headers:
        parts.append(f'<th scope="col">{_esc(header)}</th>')
    parts.append("</tr></thead><tbody>")
    for row in rows:
        parts.append("<tr>")
        for cell in row:
            parts.append(f"<td>{cell}</td>")
        parts.append("</tr>")
    parts.append("</tbody></table>")
    return "".join(parts)


def _kv_table(pairs: list[tuple[str, str]]) -> str:
    """Two-column Metric/Value table; values are trusted (pre-escaped/formatted)."""
    return _table(["Metric", "Value"], [[_esc(label), value] for label, value in pairs])


def _section(anchor: str, heading: str, body: str) -> str:
    return (
        f'<section class="ei-section" id="{anchor}">'
        f"<h2>{_esc(heading)}</h2>{body}</section>"
    )


def _provenance(dataset_label: Any, generated_at: Any) -> str:
    label = str(dataset_label).strip() if dataset_label else _NOT_PROVIDED
    when = _date_str(generated_at) or _NOT_PROVIDED
    return (
        '<p class="ei-provenance">Provenance: Dataset: '
        f"{_esc(label)} &middot; Generated: {_esc(when)}</p>"
    )


def _period_label(record: Any, fallback_index: int) -> str:
    if isinstance(record, dict):
        for key in ("period", "period_label", "label", "name"):
            if record.get(key) is not None:
                return _esc(record[key])
        index = _num_or_none(record.get("index"))
        if index is not None:
            return f"Period {int(index) + 1}"
    return f"Period {fallback_index + 1}"


def _yes_no(value: Any) -> str:
    if value is None:
        return _NOT_PROVIDED
    return "Yes" if bool(value) else "No"


def _ee_disclaimer_text(data: dict) -> str:
    """EE disclaimer: input verbatim > app.main constant (if loaded) > fallback."""
    supplied = _get(data, "disclaimer")
    if supplied:
        return str(supplied)
    # Avoid importing equity_insights.app.main here: Agent 11's main.py imports
    # this builder, so a top-level (or forced) import would be circular.
    # If main is already loaded (the normal endpoint path), honour its
    # constant; otherwise use the verbatim fallback copy in templates.py.
    main_mod = sys.modules.get("equity_insights.app.main")
    if main_mod is not None:
        value = getattr(main_mod, "EE_DISCLAIMER", None)
        if value:
            return str(value)
    return EE_DISCLAIMER_FALLBACK


def _evidence_disclaimer_text(data: dict) -> str:
    supplied = _get(data, "disclaimer")
    if supplied:
        return str(supplied)
    try:  # pure-constants module, always safe to import
        from equity_insights.evidence.categories import DISCLAIMER as _ev_disclaimer

        if _ev_disclaimer:
            return str(_ev_disclaimer)
    except Exception:
        pass
    return EVIDENCE_DISCLAIMER


# ---------------------------------------------------------------------------
# Header
# ---------------------------------------------------------------------------


def report_header(title: str, generated_at: Any, assumptions_note: str = "") -> str:
    """HTML fragment: inline print CSS (scoped ``.ei-report``) + report header."""
    heading = str(title) if title else "Equity Insights Report"
    when = _date_str(generated_at) or _NOT_PROVIDED
    parts = [
        style_tag(),
        '<header class="ei-report-header">',
        f"<h1>{_esc(heading)}</h1>",
        f'<p class="ei-meta">Generated: {_esc(when)}</p>',
    ]
    if assumptions_note:
        parts.append(f'<p class="ei-assumptions-note">{_esc(assumptions_note)}</p>')
    parts.append("</header>")
    return "".join(parts)


def _wrap(title: str, generated_at: Any, section_html: str, *, assumptions_note: str = "") -> str:
    return (
        report_header(title, generated_at, assumptions_note)
        + f'<main class="ei-report">{section_html}</main>'
    )


# ---------------------------------------------------------------------------
# Workforce planning
# ---------------------------------------------------------------------------


def _workforce_body(
    forecast: Any,
    financial: Any,
    *,
    generated_at: Any = "",
    opening_label: str = "",
) -> str:
    data = _to_dict(forecast)
    records_raw = _get(data, "records", "period_records")
    if not isinstance(records_raw, list):
        periods_raw = data.get("periods")
        records_raw = periods_raw if isinstance(periods_raw, list) else []
    records = [r if isinstance(r, dict) else _to_dict(r) for r in records_raw]

    initial = _get(data, "initial_opening", "opening_by_level", "opening")
    opening_total = _num_or_none(_get(data, "opening_total"))
    if opening_total is None and records:
        opening_total = _num_or_none(records[0].get("opening_total"))
    if opening_total is None:
        opening_total = _sum_dict_values(initial)
    if opening_total is None and records:
        opening_total = _sum_dict_values(records[0].get("opening_by_level"))

    closing_total = _num_or_none(_get(data, "closing_total", "final_total"))
    if closing_total is None:
        closing_total = _sum_dict_values(_get(data, "closing_by_level"))
    if closing_total is None and records:
        closing_total = _num_or_none(records[-1].get("closing_total"))
    if closing_total is None and records:
        closing_total = _sum_dict_values(records[-1].get("closing_by_level"))

    net_change = None
    if opening_total is not None and closing_total is not None:
        net_change = closing_total - opening_total

    reconciled = data.get("reconciled") if "reconciled" in data else None

    dataset_label = (
        opening_label
        or _get(data, "dataset_label", "dataset", "dataset_version", "label", "name")
        or _NOT_PROVIDED
    )

    summary_pairs = [
        ("Opening total", _fmt(opening_total)),
        ("Closing total", _fmt(closing_total)),
        ("Net change", _fmt(net_change)),
        ("Periods", _fmt(len(records), decimals=0) if records else _NOT_PROVIDED),
        ("Reconciled", _yes_no(reconciled)),
    ]
    exec_body = _kv_table(summary_pairs)
    if opening_label:
        exec_body += f"<p>Opening label: {_esc(opening_label)}</p>"

    rows: list[list[str]] = []
    for pos, record in enumerate(records):
        rec_opening = _num_or_none(record.get("opening_total"))
        if rec_opening is None:
            rec_opening = _sum_dict_values(record.get("opening_by_level"))
        rec_closing = _num_or_none(record.get("closing_total"))
        if rec_closing is None:
            rec_closing = _sum_dict_values(record.get("closing_by_level"))
        rec_net = None
        if rec_opening is not None and rec_closing is not None:
            rec_net = rec_closing - rec_opening
        exits = _num_or_none(_get(record, "total_exits", "exits", "exit_total"))
        if exits is None:
            exits = _sum_dict_values(record.get("total_exits_by_level"))
        rows.append(
            [
                _period_label(record, pos),
                _fmt(rec_opening),
                _fmt(rec_closing),
                _fmt(rec_net),
                _fmt(exits),
            ]
        )
    if not rows:
        rows = [["Not provided", _NOT_PROVIDED, _NOT_PROVIDED, _NOT_PROVIDED, _NOT_PROVIDED]]
    results_body = _table(
        ["Period", "Opening total", "Closing total", "Net change", "Total exits"],
        rows,
        caption="Headcount totals per period",
    )

    parts = [_section("ei-workforce-summary", "Executive summary", exec_body)]
    parts.append(_section("ei-workforce-results", "Results by period", results_body))

    if financial is not None:
        fin = _to_dict(financial)
        fin_periods_raw = _get(fin, "periods", "records")
        fin_periods = (
            [p if isinstance(p, dict) else _to_dict(p) for p in fin_periods_raw]
            if isinstance(fin_periods_raw, list)
            else []
        )
        currency = _get(fin, "currency") or _NOT_PROVIDED
        fin_total = _num_or_none(_get(fin, "total_cost", "total"))
        if fin_total is None and fin_periods:
            costs = [_num_or_none(_get(p, "total", "total_cost")) for p in fin_periods]
            if None not in costs:
                fin_total = sum(costs)
        fin_rows: list[list[str]] = []
        for pos, period in enumerate(fin_periods):
            fin_rows.append(
                [
                    _period_label(period, pos),
                    _fmt(_num_or_none(period.get("remuneration"))),
                    _fmt(_num_or_none(period.get("recruitment_cost"))),
                    _fmt(_num_or_none(period.get("onboarding_cost"))),
                    _fmt(_num_or_none(period.get("training_cost"))),
                    _fmt(_num_or_none(period.get("replacement_cost"))),
                    _fmt(_num_or_none(_get(period, "total", "total_cost"))),
                ]
            )
        if fin_rows:
            fin_rows.append(
                ["Total", "", "", "", "", "", _fmt(fin_total)]
            )
        else:
            fin_rows = [[_NOT_PROVIDED, _NOT_PROVIDED, _NOT_PROVIDED, _NOT_PROVIDED,
                         _NOT_PROVIDED, _NOT_PROVIDED, _fmt(fin_total)]]
        fin_body = (
            f"<p>Currency: {_esc(currency)}</p>"
            + _table(
                ["Period", "Remuneration", "Recruitment cost", "Onboarding cost",
                 "Training cost", "Replacement cost", "Total"],
                fin_rows,
                caption="Financial summary per period",
            )
        )
        parts.append(_section("ei-workforce-financial", "Financial summary", fin_body))

    methodology_body = (
        "<p>Reconciled flow identity: "
        + _esc(
            "closing(level) = opening(level) - exits(level) "
            "- promotions_out(level) + promotions_in(level) + hires(level); "
            "promotions net to zero on total headcount, so "
            "closing_total = opening_total - total_exits + hires. "
            f"Reconciled: {_yes_no(reconciled)}."
        )
        + "</p><p>Limitations: aggregate flows only, with no individual-level "
        "modelling. Exit rates are fractions of opening headcount for the "
        "chosen period length, and that periodicity is the caller's choice. "
        "This is descriptive planning information only, not a determination "
        "of legal compliance; it is not legally authoritative and requires "
        "qualified human review before any decision.</p>"
    )
    parts.append(
        _section("ei-workforce-methodology", "Methodology & limitations", methodology_body)
    )
    parts.append(_provenance(dataset_label, generated_at))
    return "".join(parts)


def workforce_planning_report(
    forecast_result_dict: Any,
    financial_dict: Any = None,
    *,
    generated_at: Any = "",
    opening_label: str = "",
) -> str:
    """Workforce planning report from ``/api/forecast`` (+ optional ``/api/financials``) dicts."""
    body = _workforce_body(
        forecast_result_dict,
        financial_dict,
        generated_at=generated_at,
        opening_label=opening_label,
    )
    return _wrap("Workforce Planning Report", generated_at, body)


# ---------------------------------------------------------------------------
# Scenario comparison
# ---------------------------------------------------------------------------


def _scenario_entries(data: dict) -> list[tuple[str, dict]]:
    raw = _get(data, "scenarios", "scenario_results", "results", "comparisons")
    entries: list[tuple[str, dict]] = []
    if isinstance(raw, dict):
        for name, value in raw.items():
            entries.append((str(name), _to_dict(value)))
    elif isinstance(raw, list):
        for pos, item in enumerate(raw):
            if isinstance(item, str):
                entries.append((item, {}))
            elif isinstance(item, dict):
                name = str(_get(item, "name", "scenario", "scenario_name") or f"Scenario {pos + 1}")
                entries.append((name, _to_dict(item)))
            else:
                converted = _to_dict(item)
                entries.append((str(_get(converted, "name") or f"Scenario {pos + 1}"), converted))
    return entries


def _final_total(entry: dict) -> float | None:
    value = _num_or_none(
        _get(entry, "final_total", "closing_total", "final", "total", "final_headcount")
    )
    if value is not None:
        return value
    series = _get(entry, "closing_series", "series", "totals", "closing_totals")
    if isinstance(series, list) and series:
        return _num_or_none(series[-1])
    periods = entry.get("periods") if isinstance(entry.get("periods"), list) else []
    if periods:
        last = periods[-1] if isinstance(periods[-1], dict) else _to_dict(periods[-1])
        return _num_or_none(_get(last, "closing_total", "total", "final_total"))
    return None


def _scenario_body(compare: Any, *, generated_at: Any = "") -> str:
    data = _to_dict(compare)
    entries = _scenario_entries(data)
    baseline_raw = _get(data, "baseline", "baseline_name", "baseline_scenario")
    baseline_dict: dict = {}
    if isinstance(baseline_raw, dict):
        baseline_dict = _to_dict(baseline_raw)
        baseline_name = str(_get(baseline_dict, "name", "scenario") or "baseline")
    else:
        baseline_name = str(baseline_raw) if baseline_raw else "baseline"
    baseline_final = _num_or_none(
        _get(data, "baseline_final_total", "baseline_total", "baseline_final")
    )
    if baseline_final is None and baseline_dict:
        baseline_final = _final_total(baseline_dict)
    if baseline_final is None:
        for name, entry in entries:
            if name == baseline_name:
                baseline_final = _final_total(entry)
                break

    summary_body = _kv_table(
        [
            ("Baseline scenario", _esc(baseline_name)),
            ("Baseline final total", _fmt(baseline_final)),
            ("Scenarios compared", _fmt(len(entries), decimals=0) if entries else _NOT_PROVIDED),
        ]
    )

    rows: list[list[str]] = []
    for name, entry in entries:
        final_total = _final_total(entry)
        deviation = _num_or_none(
            _get(entry, "deviation_from_baseline_final", "deviation", "delta", "change")
        )
        if deviation is None and final_total is not None and baseline_final is not None:
            deviation = final_total - baseline_final
        deviation_pct = _NOT_PROVIDED
        if deviation is not None and baseline_final not in (None, 0.0):
            deviation_pct = f"{(deviation / baseline_final * 100.0):,.1f}%"
        rows.append([_esc(name), _fmt(final_total), _fmt(deviation), deviation_pct])
    if not rows:
        rows = [[_NOT_PROVIDED, _NOT_PROVIDED, _NOT_PROVIDED, _NOT_PROVIDED]]
    table_body = _table(
        ["Scenario", "Final total", "Deviation from baseline", "Deviation (%)"],
        rows,
        caption="Final totals and deviation from baseline, per scenario",
    )
    provenance = _provenance(
        _get(data, "dataset_label", "dataset", "dataset_version", "label"), generated_at
    ) if generated_at else ""
    return (
        _section("ei-scenario-summary", "Executive summary", summary_body)
        + _section("ei-scenario-comparison", "Scenario comparison", table_body)
        + provenance
    )


def scenario_comparison_report(compare_dict: Any, *, generated_at: Any = "") -> str:
    """Scenario comparison report from a ``/api/scenarios/compare``-shaped dict."""
    return _wrap(
        "Scenario Comparison Report",
        generated_at,
        _scenario_body(compare_dict, generated_at=generated_at),
    )


# ---------------------------------------------------------------------------
# Employment-equity planning
# ---------------------------------------------------------------------------


def _normalise_ee_levels(data: dict) -> list[tuple[str, dict, dict]]:
    """Return [(level, level_dict, {group: entry_dict})] from visible data only."""
    threshold = _get(data, "small_group_threshold", "threshold", default=MIN_GROUP_SIZE)
    if type(threshold) is not int or not MIN_GROUP_SIZE <= threshold <= 100000:
        raise ValueError("Invalid small-group threshold")
    raw = data.get("levels")
    out: list[tuple[str, dict, dict]] = []
    if isinstance(raw, dict):
        items = list(raw.items())
    elif isinstance(raw, list):
        items = []
        for pos, item in enumerate(raw):
            item_dict = _to_dict(item)
            name = str(_get(item_dict, "level", "name") or f"Level {pos + 1}")
            items.append((name, item_dict))
    else:
        items = []
    for level_name, level_value in items:
        level_dict = _to_dict(level_value)
        groups_raw = _get(level_dict, "groups", "by_group", "group_shares")
        groups: dict[str, dict] = {}
        if isinstance(groups_raw, dict):
            source = groups_raw
        elif isinstance(level_dict.get("groups"), list):
            source = {}
            for entry in level_dict["groups"]:  # type: ignore[union-attr]
                entry_dict = _to_dict(entry)
                gname = str(_get(entry_dict, "group", "name") or "")
                if gname:
                    source[gname] = entry_dict
        else:
            # Level mapping group -> share/count directly (skip metadata keys).
            source = {
                k: v
                for k, v in level_dict.items()
                if k not in ("suppressed_count", "share_denominator", "denominator_note", "total")
            }
        withheld = 0
        for group_name, group_value in source.items():
            entry = _to_dict(group_value)
            count = _num_or_none(_get(entry, "count", "headcount"))
            if (entry.get("suppressed") or entry.get("visible") is False or
                    count is None or count < threshold or not count.is_integer()):
                withheld += 1
                continue
            groups[str(group_name)] = entry
        if (withheld or level_dict.get("suppressed_count")
                or level_dict.get("share_denominator") == "visible_groups_only_excluding_suppressed"):
            reported = _num_or_none(level_dict.get("suppressed_count")) or 0
            level_dict = {**level_dict, "withheld": True, "suppressed_count": max(reported, withheld),
                          "denominator_note": "Workforce shares and gaps withheld because some groups are suppressed."}
        out.append((str(level_name), level_dict, groups))
    return out


def _package_summary_view(package_summary: Any) -> dict:
    data = _to_dict(package_summary)
    for key in ("active", "package", "summary"):
        nested = data.get(key)
        if isinstance(nested, dict) and (
            "package_id" in nested or "targets" in nested or "version" in nested
        ):
            return _to_dict(nested)
    return data


def _target_count(package: dict) -> float | None:
    explicit = _num_or_none(_get(package, "target_count", "targets_count", "n_targets"))
    if explicit is not None:
        return explicit
    targets = package.get("targets")
    if isinstance(targets, (list, dict)):
        return float(len(targets))
    # Visible EE entries may carry target_percent; count those if nothing else.
    return None


def _ee_body(ee_analysis: Any, package_summary: Any = None, *, generated_at: Any = "") -> str:
    data = _to_dict(ee_analysis)
    for key in ("ee_analysis", "analysis", "ee"):
        nested = data.get(key)
        if isinstance(nested, dict) and ("levels" in nested or "status" in nested):
            data = _to_dict(nested)
            break

    levels = _normalise_ee_levels(data)
    suppressed_total = _num_or_none(
        _get(data, "suppressed_count", "suppressed_groups_count", "suppressed_total")
    )
    if suppressed_total is None and levels:
        per_level_sum = 0.0
        seen = False
        for _name, level_dict, _groups in levels:
            value = _num_or_none(level_dict.get("suppressed_count"))
            if value is not None:
                per_level_sum += value
                seen = True
        suppressed_total = per_level_sum if seen else None

    summary_body = _kv_table(
        [
            ("Sector", _esc(_get(data, "sector") or _NOT_PROVIDED)),
            ("Status", _esc(_get(data, "status") or _NOT_PROVIDED)),
            ("Reason", _esc(_get(data, "reason") or _NOT_PROVIDED)),
            (
                "Small-group suppression threshold",
                _fmt(_num_or_none(_get(data, "small_group_threshold", "threshold", default=MIN_GROUP_SIZE))),
            ),
            ("Suppressed groups (count only)", _fmt(suppressed_total)),
        ]
    )

    parts = [_section("ei-ee-summary", "Executive summary", summary_body)]

    if not levels:
        parts.append(
            _section(
                "ei-ee-levels",
                "Representation by level",
                f"<p>{_NOT_PROVIDED}: no per-level representation data provided.</p>",
            )
        )
    for idx, (level_name, level_dict, groups) in enumerate(levels):
        rows: list[list[str]] = []
        for group_name, entry in groups.items():
            share_value = _num_or_none(
                _get(entry, "representation_share", "share", "representation")
            )
            target_percent = _num_or_none(entry.get("target_percent", entry.get("target")))
            if target_percent is not None:
                target_text = f"{target_percent:,.1f}%"
            elif _num_or_none(entry.get("target_share")) is not None:
                target_text = _pct(entry.get("target_share"))
            else:
                target_text = _NOT_PROVIDED
            gap_value = _num_or_none(
                _get(entry, "representation_gap", "gap", "gap_share")
            )
            if gap_value is None and _num_or_none(entry.get("gap_percent")) is not None:
                gap_text = f"{float(entry['gap_percent']):,.1f} pp"  # type: ignore[arg-type]
            else:
                gap_text = _pct_points(gap_value)
            rows.append(
                [
                    _esc(group_name),
                    _fmt(_num_or_none(_get(entry, "count", "headcount"))),
                    "Withheld" if level_dict.get("withheld") else _pct(share_value),
                    target_text,
                    "Withheld" if level_dict.get("withheld") else gap_text,
                ]
            )
        if not rows:
            rows = [[_NOT_PROVIDED, _NOT_PROVIDED, _NOT_PROVIDED, _NOT_PROVIDED, _NOT_PROVIDED]]
        level_body = ""
        denominator_note = _get(level_dict, "denominator_note", "share_denominator")
        if denominator_note:
            level_body += f"<p>{_esc(denominator_note)}</p>"
        level_body += _table(
            ["Group", "Count", "Representation share", "Target", "Representation gap"],
            rows,
            caption=f"Visible groups at {level_name}",
        )
        anchor = f"ei-ee-level-{idx + 1}"
        parts.append(
            f'<section class="ei-section" id="{anchor}">'
            f"<h3>{_esc(level_name)}</h3>{level_body}</section>"
        )

    disclaimer = _ee_disclaimer_text(data)
    disclaimer_body = (
        f'<div class="ei-disclaimer"><p>{_esc(disclaimer)}</p>'
        f"<p>{_esc(EE_DISCLAIMER_SUPPLEMENT)}</p></div>"
        "<p>Aggregate-only analysis. Groups below the suppression threshold "
        "are withheld: only visible (non-suppressed) groups are shown above.</p>"
    )
    parts.append(_section("ei-ee-disclaimer", "Disclaimer", disclaimer_body))

    package = _package_summary_view(data.get("package") or package_summary)
    package_body = _kv_table(
        [
            ("Analysis date", _esc(data.get("as_of") or _NOT_PROVIDED)),
            ("Applicability", _esc(data.get("qualification") or _NOT_PROVIDED)),
            ("Documented effective dates", _esc(_to_dict(package.get("effective")).get("basis") or _NOT_PROVIDED)),
            ("Currency review", _esc(_to_dict(package.get("currency")).get("reason") or _NOT_PROVIDED)),
            ("Package ID", _esc(_get(package, "package_id", "id") or _NOT_PROVIDED)),
            ("Version", _esc(_get(package, "version") or _NOT_PROVIDED)),
            ("Status", _esc(_get(package, "status") or _NOT_PROVIDED)),
            ("Activation ready", _yes_no(package.get("activation_ready")) if "activation_ready" in package else _NOT_PROVIDED),
            ("Sector", _esc(_get(package, "sector") or _NOT_PROVIDED)),
            ("Target count", _fmt(_target_count(package))),
        ]
    )
    package_body += (
        "<p>Currency note: please verify against REGULATORY_SOURCES.md "
        "before relying on any target in this report; statutory values are "
        "data in regulatory packages, not code, and targets are only as "
        "reliable as their verification status in the package.</p>"
    )
    parts.append(_section("ei-ee-regulatory", "Regulatory appendix", package_body))
    if generated_at:
        parts.append(_provenance(_get(data, "dataset_label", "dataset"), generated_at))
    return "".join(parts)


def ee_planning_report(
    ee_analysis_dict: Any,
    package_summary: dict | None = None,
    *,
    generated_at: Any = "",
) -> str:
    """EE planning report from a ``/api/ee/analysis``-shaped dict + package summary."""
    return _wrap(
        "Employment Equity Planning Report",
        generated_at,
        _ee_body(ee_analysis_dict, package_summary, generated_at=generated_at),
    )


# ---------------------------------------------------------------------------
# Succession
# ---------------------------------------------------------------------------


def _succession_body(summary: Any, *, generated_at: Any = "") -> str:
    data = _to_dict(summary)
    for key in ("succession_summary", "summary", "report"):
        nested = data.get(key)
        if isinstance(nested, dict) and ("levels" in nested or "warnings" in nested):
            data = _to_dict(nested)
            break

    levels_raw = _get(data, "levels", "by_level", "level_assessments", "level_summaries")
    levels: list[tuple[str, dict]] = []
    if isinstance(levels_raw, dict):
        levels = [(str(k), _to_dict(v)) for k, v in levels_raw.items()]
    elif isinstance(levels_raw, list):
        for pos, item in enumerate(levels_raw):
            entry = _to_dict(item)
            name = str(_get(entry, "level", "name") or f"Level {pos + 1}")
            levels.append((name, entry))

    summary_body = _kv_table(
        [
            ("Critical vacancies (total)", _fmt(_num_or_none(_get(data, "critical_vacancies_total", "critical_vacancies")))),
            ("Internal fill capacity", _fmt(_num_or_none(data.get("internal_fill_capacity")))),
            ("External recruitment required", _fmt(_num_or_none(data.get("external_recruitment_required")))),
            ("Training investment estimate", _fmt(_num_or_none(data.get("training_investment_estimate")))),
            ("Development timeline (periods)", _fmt(_num_or_none(data.get("development_timeline_periods")))),
        ]
    )

    rows: list[list[str]] = []
    for name, entry in levels:
        opening = _num_or_none(_get(entry, "opening_headcount", "headcount", "opening"))
        closing = _num_or_none(_get(entry, "closing_headcount", "closing"))
        retirements = _num_or_none(
            _get(entry, "cumulative_retirements", "retirements", "retirement_exposure_count")
        )
        pipeline = _num_or_none(_get(entry, "pipeline_capacity", "pipeline"))
        coverage = _num_or_none(_get(entry, "coverage_ratio", "coverage"))
        risk = _get(entry, "risk") or _NOT_PROVIDED
        bottleneck = _get(entry, "bottleneck")
        risk_text = _esc(risk)
        if bottleneck is True:
            risk_text += " (bottleneck)"
        rows.append(
            [
                _esc(name),
                _fmt(opening),
                _fmt(closing),
                _fmt(retirements),
                _fmt(pipeline),
                _fmt(coverage, decimals=2),
                risk_text,
            ]
        )
    if not rows:
        rows = [[_NOT_PROVIDED] * 7]
    table_body = _table(
        ["Level", "Opening headcount", "Closing headcount",
         "Cumulative retirements", "Pipeline capacity", "Coverage ratio", "Risk"],
        rows,
        caption="Succession capacity per level (aggregate only)",
    )

    warnings_raw = _get(data, "warnings")
    if isinstance(warnings_raw, list) and warnings_raw:
        warnings_body = "<ul>" + "".join(
            f"<li>{_esc(w)}</li>" for w in warnings_raw
        ) + "</ul>"
    elif isinstance(warnings_raw, str) and warnings_raw:
        warnings_body = f"<ul><li>{_esc(warnings_raw)}</li></ul>"
    else:
        warnings_body = f"<p>No warnings provided.</p>"

    assumptions_raw = data.get("assumptions") if isinstance(data.get("assumptions"), dict) else {}
    assumptions: dict[str, Any] = dict(_to_dict(assumptions_raw))
    # Fall back to top-level keys (alternate shapes / config echo).
    for key in (
        "promotion_readiness_rate", "readiness_rate", "readiness_window_periods",
        "leadership_levels", "critical_levels", "high_risk_coverage_threshold",
        "training_cost_per_promotion",
    ):
        if key not in assumptions and data.get(key) is not None:
            assumptions[key] = data[key]

    label_map = [
        ("promotion_readiness_rate", "Promotion readiness rate"),
        ("readiness_rate", "Readiness rate"),
        ("readiness_window_periods", "Readiness window (periods)"),
        ("leadership_levels", "Leadership levels"),
        ("critical_levels", "Critical levels"),
        ("high_risk_coverage_threshold", "High-risk coverage threshold"),
        ("training_cost_per_promotion", "Training cost per promotion"),
        ("training_source", "Training source"),
        ("period_count", "Period count"),
        ("hires_total", "Hires (total)"),
        ("promotions_in_total", "Promotions in (total)"),
        ("coverage_cap", "Coverage cap"),
        ("coverage_definition", "Coverage definition"),
        ("critical_vacancies_definition", "Critical vacancies definition"),
    ]
    pairs: list[tuple[str, str]] = []
    seen_keys: set[str] = set()
    for key, label in label_map:
        if key not in assumptions:
            continue
        seen_keys.add(key)
        value = assumptions[key]
        if key in ("promotion_readiness_rate", "readiness_rate"):
            number = _num_or_none(value)
            text = (
                f"{_fmt(number, decimals=2)} ({_pct(number)})"
                if number is not None
                else _NOT_PROVIDED
            )
        elif isinstance(value, list):
            text = _esc(", ".join(str(v) for v in value)) or _NOT_PROVIDED
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            text = _fmt(value)
        elif value is None:
            text = _NOT_PROVIDED
        else:
            text = _esc(value)
        pairs.append((label, text))
    for key in assumptions:
        if key in seen_keys:
            continue
        value = assumptions[key]
        if isinstance(value, list):
            text = _esc(", ".join(str(v) for v in value)) or _NOT_PROVIDED
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            text = _fmt(value)
        elif value is None:
            text = _NOT_PROVIDED
        else:
            text = _esc(value)
        pairs.append((str(key), text))
    if not pairs:
        pairs = [("Assumptions", _NOT_PROVIDED)]
    assumptions_body = _kv_table(pairs)
    assumptions_body += (
        "<p>Readiness is an explicit assumption, not observed data: no "
        "individuals are assessed, ranked or selected.</p>"
    )

    return (
        _section("ei-succession-summary", "Executive summary", summary_body)
        + _section("ei-succession-levels", "Succession by level", table_body)
        + _section("ei-succession-warnings", "Warnings", warnings_body)
        + _section("ei-succession-assumptions", "Assumptions (including readiness rate)", assumptions_body)
        + (_provenance(_get(data, "dataset_label", "dataset"), generated_at) if generated_at else "")
    )


def succession_report(succession_summary_dict: Any, *, generated_at: Any = "") -> str:
    """Succession report from a ``succession_summary``-shaped dict (aggregate only)."""
    return _wrap(
        "Succession Planning Report",
        generated_at,
        _succession_body(succession_summary_dict, generated_at=generated_at),
    )


# ---------------------------------------------------------------------------
# Evidence summary
# ---------------------------------------------------------------------------


def _evidence_body(export: Any, *, generated_at: Any = "") -> str:
    if isinstance(export, list):
        data: dict = {"items": _to_jsonable(export)}
    else:
        data = _to_dict(export)
    for key in ("evidence_export", "export", "report"):
        nested = data.get(key)
        if isinstance(nested, dict) and ("items" in nested or "completeness" in nested):
            data = _to_dict(nested)
            break

    items_raw = _get(data, "items", "evidence_items", "evidence")
    items: list[dict] = []
    if isinstance(items_raw, list):
        items = [_to_dict(item) for item in items_raw]

    completeness = data.get("completeness") if isinstance(data.get("completeness"), dict) else {}
    if not completeness and ("by_status" in data or "total" in data):
        completeness = {k: data[k] for k in ("total", "by_status", "by_category", "overdue_review", "expired_count", "coverage_ratio") if k in data}
    completeness = _to_dict(completeness)

    disclaimer = _evidence_disclaimer_text(data)

    total_value = _num_or_none(completeness.get("total"))
    if total_value is None and items:
        total_value = float(len(items))
    summary_body = _kv_table(
        [
            ("Total items", _fmt(total_value)),
            ("Overdue for review", _fmt(_num_or_none(completeness.get("overdue_review")))),
            ("Expired count", _fmt(_num_or_none(completeness.get("expired_count")))),
            ("Coverage ratio", _fmt(_num_or_none(completeness.get("coverage_ratio")), decimals=2)),
            ("Audit trail count", _fmt(_num_or_none(_get(data, "audit_trail_count", "audit_count")))),
            ("Generated for", _esc(_get(data, "generated_for") or _NOT_PROVIDED)),
        ]
    )

    def _count_table(title: str, mapping: Any) -> str:
        rows = []
        if isinstance(mapping, dict):
            for key, value in mapping.items():
                rows.append([_esc(key), _fmt(_num_or_none(value))])
        if not rows:
            rows = [[_NOT_PROVIDED, _NOT_PROVIDED]]
        return _table(["Category", "Count"], rows, caption=title)

    completeness_body = (
        summary_body
        + "<h3>By status</h3>"
        + _count_table("Items by status", completeness.get("by_status"))
        + "<h3>By category</h3>"
        + _count_table("Items by category", completeness.get("by_category"))
    )

    rows = []
    for item in items:
        rows.append(
            [
                _esc(_get(item, "title", "name") or _NOT_PROVIDED),
                _esc(_get(item, "category") or _NOT_PROVIDED),
                _esc(_get(item, "status") or _NOT_PROVIDED),
                _esc(_get(item, "review_due", "reviewDue", "due_date") or _NOT_PROVIDED),
            ]
        )
    if not rows:
        rows = [[_NOT_PROVIDED, _NOT_PROVIDED, _NOT_PROVIDED, _NOT_PROVIDED]]
    items_body = _table(
        ["Title", "Category", "Status", "Review due"],
        rows,
        caption="Evidence items",
    )

    return (
        f'<div class="ei-disclaimer"><p>{_esc(disclaimer)}</p></div>'
        + _section("ei-evidence-completeness", "Completeness", completeness_body)
        + _section("ei-evidence-items", "Evidence items", items_body)
        + (_provenance(_get(data, "dataset_label", "dataset"), generated_at) if generated_at else "")
    )


def evidence_summary_report(evidence_export_dict: Any, *, generated_at: Any = "") -> str:
    """Evidence summary from an ``EvidenceStore.export_report``-shaped dict."""
    return _wrap(
        "Evidence Summary Report",
        generated_at,
        _evidence_body(evidence_export_dict, generated_at=generated_at),
    )


# ---------------------------------------------------------------------------
# Stress (hypothetical)
# ---------------------------------------------------------------------------


def _series_from_value(value: Any) -> list[float | None]:
    if value is None:
        return []
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = _num_or_none(value)
        return [number] if number is not None else []
    if isinstance(value, list):
        out: list[float | None] = []
        for item in value:
            if isinstance(item, dict):
                number = _num_or_none(
                    _get(
                        item, "closing_total", "total", "final_total", "value",
                        "stressed", "baseline", "closing_total_mean",
                        "closing_total_p50", "mean", "p50",
                    )
                )
                out.append(number)
            else:
                out.append(_num_or_none(item))
        return out
    if isinstance(value, dict):
        for key in ("closing_series", "series", "totals", "closing_totals", "periods"):
            if isinstance(value.get(key), list):
                return _series_from_value(value[key])
        number = _num_or_none(
            _get(value, "final_total", "closing_total", "total", "final")
        )
        return [number] if number is not None else []
    return []


def _last_number(series: list[float | None]) -> float | None:
    for value in reversed(series):
        if value is not None:
            return value
    return None


def _stress_body(stress: Any, *, generated_at: Any = "") -> str:
    data = _to_dict(stress)
    for key in ("stress_report", "stress", "result"):
        nested = data.get(key)
        if isinstance(nested, dict) and nested and nested is not data:
            # Only unwrap when the outer dict carries no stress data itself.
            if not any(k in data for k in ("baseline", "stressed", "periods", "assumptions", "scenarios")):
                data = _to_dict(nested)
            break

    baseline_series = _series_from_value(
        _get(data, "baseline_totals", "baseline_series", "baseline_closing_totals", "baseline_periods")
    )
    stressed_series = _series_from_value(
        _get(data, "stressed_totals", "stressed_series", "stressed_closing_totals", "stressed_periods", "stress_totals", "stress_series", "stress_closing_totals")
    )

    entries = _scenario_entries(data)
    if entries and (not baseline_series or not stressed_series):
        baseline_raw = _get(data, "baseline", "baseline_name", "baseline_scenario")
        baseline_name = str(baseline_raw) if baseline_raw else "baseline"
        stressed_entry: dict | None = None
        baseline_entry: dict | None = None
        for name, entry in entries:
            if name == baseline_name and baseline_entry is None:
                baseline_entry = entry
            lowered = name.lower()
            if stressed_entry is None and ("stress" in lowered or "shock" in lowered):
                stressed_entry = entry
        if stressed_entry is None:
            for name, entry in entries:
                if name != baseline_name:
                    stressed_entry = entry
                    break
        if baseline_entry is not None and not baseline_series:
            baseline_series = _series_from_value(
                _get(baseline_entry, "closing_series", "series", "totals")
            ) or _series_from_value(baseline_entry)
        if stressed_entry is not None and not stressed_series:
            stressed_series = _series_from_value(
                _get(stressed_entry, "closing_series", "series", "totals")
            ) or _series_from_value(stressed_entry)

    if not baseline_series:
        baseline_series = _series_from_value(data.get("baseline")) \
            if not isinstance(data.get("baseline"), str) else []
    if not stressed_series:
        for key in ("stressed", "stress_scenario", "stressed_scenario", "stressed_result", "shock_result", "shocked", "shocked_scenario"):
            candidate = data.get(key)
            if candidate is not None and not isinstance(candidate, str):
                stressed_series = _series_from_value(candidate)
                if stressed_series:
                    break

    baseline_final = _num_or_none(
        _get(data, "baseline_final_total", "baseline_closing_total", "baseline_total")
    )
    if baseline_final is None:
        baseline_final = _last_number(baseline_series)
    stressed_final = _num_or_none(
        _get(data, "stressed_final_total", "stressed_closing_total", "stressed_total", "stress_final_total", "stress_total")
    )
    if stressed_final is None:
        stressed_final = _last_number(stressed_series)

    # Per-period rows: explicit period records win, else align series / deltas.
    period_rows: list[tuple[str, float | None, float | None, float | None]] = []
    explicit_periods = _get(data, "periods", "per_period", "period_results")
    deltas_raw = _get(data, "period_deltas", "deltas", "delta_series")
    if isinstance(explicit_periods, list) and explicit_periods:
        for pos, item in enumerate(explicit_periods):
            record = _to_dict(item)
            label = _period_label(record, pos)
            base_val = _num_or_none(
                _get(record, "baseline_closing", "baseline_closing_total", "baseline_total", "baseline", "baseline_closing_total_mean", "closing_total")
            )
            if base_val is None and pos < len(baseline_series):
                base_val = baseline_series[pos]
            stress_val = _num_or_none(
                _get(record, "stressed_closing", "stressed_closing_total", "stressed_total", "stressed", "stress_total", "closing_total_mean", "closing_total_p50", "mean", "p50")
            )
            if stress_val is None and pos < len(stressed_series):
                stress_val = stressed_series[pos]
            delta_val = _num_or_none(_get(record, "delta", "change", "deviation"))
            if delta_val is None and base_val is not None and stress_val is not None:
                delta_val = stress_val - base_val
            period_rows.append((label, base_val, stress_val, delta_val))
    else:
        length = max(len(baseline_series), len(stressed_series))
        delta_series = _series_from_value(deltas_raw) if isinstance(deltas_raw, list) else []
        for pos in range(length):
            base_val = baseline_series[pos] if pos < len(baseline_series) else None
            stress_val = stressed_series[pos] if pos < len(stressed_series) else None
            delta_val = delta_series[pos] if pos < len(delta_series) else None
            if delta_val is None and base_val is not None and stress_val is not None:
                delta_val = stress_val - base_val
            period_rows.append((f"Period {pos + 1}", base_val, stress_val, delta_val))

    delta_final = None
    if baseline_final is not None and stressed_final is not None:
        delta_final = stressed_final - baseline_final

    banner = (
        '<div class="ei-warn"><p><strong>HYPOTHETICAL</strong> — illustrative '
        "stress assumptions only; this is not a forecast and does not "
        "describe a predicted outcome.</p></div>"
    )

    summary_body = _kv_table(
        [
            ("Baseline final total", _fmt(baseline_final)),
            ("Stressed final total (HYPOTHETICAL)", _fmt(stressed_final)),
            ("Final-total delta (stressed − baseline)", _fmt(delta_final)),
        ]
    )

    if "shortfall_total" in data and "total_delta" in data:
        currency = data.get("currency") or _NOT_PROVIDED
        summary_body += _kv_table([
            (f"Baseline cost ({currency})", _fmt(data.get("baseline_total"))),
            (f"Stressed cost ({currency})", _fmt(data.get("stressed_total"))),
            (f"Cost change ({currency})", _fmt(data.get("total_delta"))),
            (f"Vacancy proxy ({currency})", _fmt(data.get("shortfall_total"))),
        ]) + "<p>Costs cover all periods and exclude the separate vacancy proxy.</p>"

    rows = [
        [label, _fmt(base_val), _fmt(stress_val), _fmt(delta_val)]
        for label, base_val, stress_val, delta_val in period_rows
    ]
    if not rows:
        rows = [[_NOT_PROVIDED, _NOT_PROVIDED, _NOT_PROVIDED, _NOT_PROVIDED]]
    periods_body = _table(
        ["Period", "Baseline headcount", "Stressed headcount (HYPOTHETICAL)", "Delta"],
        rows,
        caption="Per-period baseline vs stressed totals (HYPOTHETICAL)",
    )

    assumptions_raw = _get(
        data, "assumptions", "stress_assumptions", "hypothetical_assumptions",
        "shock", "shock_config", "config",
    )
    assumption_items: list[str] = []
    if isinstance(assumptions_raw, list):
        for item in assumptions_raw:
            if isinstance(item, dict):
                text = _get(item, "label", "name", "description", "assumption", "text")
                if text is None:
                    text = "; ".join(f"{k}: {v}" for k, v in _to_dict(item).items())
                assumption_items.append(str(text))
            else:
                assumption_items.append(str(item))
    elif isinstance(assumptions_raw, dict):
        for key, value in assumptions_raw.items():
            assumption_items.append(f"{key}: {value}")
    elif isinstance(assumptions_raw, str) and assumptions_raw:
        assumption_items.append(assumptions_raw)
    if assumption_items:
        assumptions_body = "<ul>" + "".join(
            f"<li>HYPOTHETICAL — {_esc(item)}</li>" for item in assumption_items
        ) + "</ul>"
    else:
        assumptions_body = "<p>HYPOTHETICAL — no stress assumptions provided.</p>"

    return (
        banner
        + _section("ei-stress-summary", "Baseline vs stressed totals (HYPOTHETICAL)", summary_body)
        + _section("ei-stress-periods", "Per-period deltas (HYPOTHETICAL)", periods_body)
        + _section("ei-stress-assumptions", "Assumptions (HYPOTHETICAL)", assumptions_body)
        + (_provenance(_get(data, "dataset_label", "dataset"), generated_at) if generated_at else "")
    )


def stress_report(stress_report_dict: Any, *, generated_at: Any = "") -> str:
    """Stress report (labelled HYPOTHETICAL) from a baseline-vs-stressed dict."""
    return _wrap(
        "Stress Test Report (HYPOTHETICAL)",
        generated_at,
        _stress_body(stress_report_dict, generated_at=generated_at),
    )


# ---------------------------------------------------------------------------
# Forecast quality (backtest / calibration)
# ---------------------------------------------------------------------------


def _rate(value: Any) -> str:
    number = _num_or_none(value)
    return _NOT_PROVIDED if number is None else _fmt(number * 100) + "%"


def _model_diagnostics(turnover: Any, simulation: Any) -> str:
    rates, sim = _to_dict(turnover), _to_dict(simulation)
    parts = []
    if rates:
        body = _kv_table([
            ("Opening exposure", _fmt(rates.get("opening_total"))),
            ("Total exits", _fmt(rates.get("total_exits"))),
            ("Voluntary rate", _rate(rates.get("voluntary_rate"))),
            ("Involuntary rate", _rate(rates.get("involuntary_rate"))),
            ("Retirement rate", _rate(rates.get("retirement_rate"))),
            ("Total exit rate", _rate(rates.get("total_exit_rate"))),
        ])
        parts.append(_section("ei-turnover", "Pooled turnover", body + f"<p>{_esc(rates.get('methodology', ''))}</p>"))
    if sim:
        body = _kv_table([
            ("Simulations", _fmt(sim.get("n_sims"))), ("Seed", _fmt(sim.get("seed"))),
            ("Deterministic closing", _fmt(sim.get("deterministic_closing_total"))),
            ("Target", _fmt(sim.get("target_total"))),
            ("Probability at least target", _rate(sim.get("probability_at_least_target"))),
        ])
        if sim.get("baseline_adjusted"):
            body += "<p>Reference adjusted for exit rates or unavailable promotions.</p>"
        rows = [[str(i)] + [_fmt(row.get(k)) for k in ("p5", "p50", "p95", "mean", "std")]
                for i, row in enumerate(sim.get("periods", []), 1)]
        if rows:
            body += _table(["Period", "P5", "P50", "P95", "Mean", "Std"], rows)
        if sim.get("sensitivity"):
            body += _table(["Changed assumption", "Mean final change"],
                           [[_esc(k), _fmt(v)] for k, v in sim["sensitivity"].items()])
        parts.append(_section("ei-simulation", "Monte Carlo", body + f"<p>{_esc(sim.get('methodology', ''))}</p>"))
    return "".join(parts)


def _quality_body(backtest_dict: Any, calibration_dict: Any, *, generated_at: Any = "",
                  turnover: Any = None, simulation: Any = None) -> str:
    backtest = _to_dict(backtest_dict)
    for key in ("backtest", "metrics", "result"):
        nested = backtest.get(key)
        if isinstance(nested, dict) and ("mae" in nested or "rmse" in nested):
            backtest = _to_dict(nested)
            break
    calibration = _to_dict(calibration_dict)
    for key in ("calibration", "diagnostics", "result"):
        nested = calibration.get(key)
        if isinstance(nested, dict) and ("actual" in nested or "p50" in nested):
            calibration = _to_dict(nested)
            break
    if not calibration.get("p50") and isinstance(calibration.get("periods"), list) and calibration["periods"]:
        last = _to_dict(calibration["periods"][-1])
        for alias, source in (
            ("p5", "closing_total_p5"), ("p50", "closing_total_p50"),
            ("p95", "closing_total_p95"),
        ):
            if alias not in calibration and source in last:
                calibration[alias] = last[source]

    has_backtest = any(k in backtest for k in ("mae", "rmse", "mape", "bias", "n"))
    if has_backtest:
        mape_value = _num_or_none(backtest.get("mape"))
        mape_text = f"{mape_value:.1%}" if mape_value is not None else _NOT_PROVIDED
        backtest_body = _kv_table(
            [
                ("MAE (mean absolute error)", _fmt(_num_or_none(backtest.get("mae")))),
                ("RMSE (root mean squared error)", _fmt(_num_or_none(backtest.get("rmse")))),
                ("MAPE (mean absolute percentage error)", mape_text),
                ("Bias (mean forecast − actual)", _fmt(_num_or_none(backtest.get("bias")))),
                ("Pairs (n)", _fmt(_num_or_none(backtest.get("n")))),
            ]
        )
    else:
        backtest_body = (
            "<p>No backtest performed. No backtest metrics provided "
            f"({_NOT_PROVIDED}).</p>"
        )

    if backtest.get("naive"):
        backtest_body += _kv_table([
            ("Training minimum", _fmt(backtest.get("min_train"))),
            ("Forecast horizon", _fmt(backtest.get("horizon"))),
            ("Last-value RMSE", _fmt(_to_dict(backtest["naive"]).get("rmse"))),
            ("Skill", _rate(_to_dict(backtest.get("out_of_sample")).get("skill_score"))),
        ])
    if backtest.get("methodology"):
        backtest_body += f"<p>{_esc(backtest['methodology'])}</p>"

    has_calibration = any(
        k in calibration for k in ("actual", "p5", "p50", "p95", "percentile_rank")
    )
    if has_calibration:
        calibration_body = _kv_table(
            [
                ("Actual final total", _fmt(_num_or_none(calibration.get("actual")))),
                ("P5", _fmt(_num_or_none(calibration.get("p5")))),
                ("P50", _fmt(_num_or_none(calibration.get("p50")))),
                ("P95", _fmt(_num_or_none(calibration.get("p95")))),
                ("Within P5–P95", _yes_no(calibration.get("within_p5_p95")) if "within_p5_p95" in calibration else _NOT_PROVIDED),
                ("Percentile rank", _pct(_num_or_none(calibration.get("percentile_rank"))) if _num_or_none(calibration.get("percentile_rank")) is not None else _NOT_PROVIDED),
                ("Deterministic close (|deterministic − actual| ≤ std)", _yes_no(calibration.get("deterministic_close")) if "deterministic_close" in calibration else _NOT_PROVIDED),
            ]
        )
    else:
        calibration_body = (
            "<p>No calibration performed. Calibration diagnostics not "
            f"provided ({_NOT_PROVIDED}).</p>"
        )

    note_body = (
        "<p>Synthetic-vs-empirical note: diagnostics computed on synthetic "
        "demonstration data, or on historical paired totals, describe fit "
        "to those data only. Modelled probabilities are not empirically "
        "validated predictions, and a well-calibrated band in-sample does "
        "not imply a forecast will track a realised path through a regime "
        "change. Treat these metrics as diagnostic, not as empirical "
        "validation of future performance.</p>"
    )

    return (
        _section("ei-quality-backtest", "Backtest metrics", backtest_body)
        + _section("ei-quality-calibration", "Calibration diagnostics", calibration_body)
        + _model_diagnostics(turnover, simulation)
        + _section("ei-quality-note", "Synthetic vs empirical note", note_body)
        + (_provenance("", generated_at) if generated_at else "")
    )


def forecast_quality_report(
    backtest_dict: Any = None,
    calibration_dict: Any = None,
    *,
    turnover: Any = None, simulation: Any = None,
    generated_at: Any = "",
) -> str:
    """Forecast-quality report from backtest and/or calibration dicts (may be ``None``)."""
    return _wrap(
        "Forecast Quality Report",
        generated_at,
        _quality_body(backtest_dict, calibration_dict, generated_at=generated_at, turnover=turnover, simulation=simulation),
    )


# ---------------------------------------------------------------------------
# Methodology appendix
# ---------------------------------------------------------------------------


def _methodology_body(metrics: Any) -> str:
    if isinstance(metrics, list):
        listed: dict[str, Any] = {}
        for pos, item in enumerate(metrics):
            entry = _to_dict(item)
            listed[str(_get(entry, "name", "metric") or f"Metric {pos + 1}")] = entry
        metrics = listed
    data = _to_dict(metrics)
    if isinstance(data.get("metrics"), dict):
        data = _to_dict(data["metrics"])
    # Single-metric shape: {definition, formula, ...}
    if "definition" in data or "formula" in data:
        name = str(_get(data, "name", "metric") or "Metric")
        data = {name: data}

    field_labels = [
        ("definition", "Definition"),
        ("formula", "Formula"),
        ("inputs", "Inputs"),
        ("denominator", "Denominator"),
        ("assumptions", "Assumptions"),
        ("limitations", "Limitations"),
        ("interpretation", "Interpretation"),
        ("methodology_version", "Methodology version"),
        ("dataset_version", "Dataset version"),
    ]
    core_keys = {"definition", "formula", "limitations"}

    sections: list[str] = []
    if data:
        for metric_name, metric_value in data.items():
            metric = _to_dict(metric_value)
            pairs: list[tuple[str, str]] = []
            for key, label in field_labels:
                if key in metric and metric[key] not in (None, ""):
                    value = metric[key]
                    pairs.append((label, _esc(value)))
                elif key in core_keys:
                    pairs.append((label, _NOT_PROVIDED))
            if not pairs:
                pairs = [
                    ("Definition", _NOT_PROVIDED),
                    ("Formula", _NOT_PROVIDED),
                    ("Limitations", _NOT_PROVIDED),
                ]
            rows = "".join(
                f"<dt>{_esc(label)}</dt><dd>{value}</dd>" for label, value in pairs
            )
            sections.append(
                '<section class="ei-section ei-methodology-metric">'
                f"<h3>{_esc(metric_name)}</h3><dl>{rows}</dl></section>"
            )
    if not sections:
        sections = [
            f"<p>No methodology metrics provided ({_NOT_PROVIDED}).</p>"
        ]
    return _section("ei-methodology-appendix", "Methodology appendix", "".join(sections))


def methodology_appendix(metrics: dict) -> str:
    """Methodology appendix from a ``/api/methodology``-shaped dict."""
    # generated_at is accepted via build_report("full", ...) header instead.
    return _wrap("Methodology Appendix", "", _methodology_body(metrics))


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------

_KIND_ALIASES = {
    "workforce": "workforce",
    "workforce_planning": "workforce",
    "workforce_report": "workforce",
    "scenario": "scenario",
    "scenario_comparison": "scenario",
    "scenarios": "scenario",
    "comparison": "scenario",
    "ee": "ee",
    "ee_planning": "ee",
    "employment_equity": "ee",
    "succession": "succession",
    "succession_planning": "succession",
    "evidence": "evidence",
    "evidence_summary": "evidence",
    "stress": "stress",
    "stress_test": "stress",
    "quality": "quality",
    "forecast_quality": "quality",
    "backtest": "quality",
    "calibration": "quality",
    "full": "full",
    "combined": "full",
    "executive": "full",
}

_VALID_KINDS = "workforce, scenario, ee, succession, evidence, stress, quality, full"


def _pick(sections: dict, *names: str) -> Any:
    for name in names:
        if name in sections:
            return sections[name]
    return None


def _has(sections: dict, *names: str) -> bool:
    return any(name in sections and sections[name] is not None for name in names)


def build_report(kind: str, **sections) -> str:
    """Dispatch to a report builder by *kind*.

    Kinds: ``workforce``, ``scenario``, ``ee``, ``succession``,
    ``evidence``, ``stress``, ``quality``, ``full``.  Unknown kind raises
    ``ValueError``.  Recognised section kwargs (aliases in parentheses):
    ``forecast`` (forecast_result, forecast_result_dict, result),
    ``financial`` (financial_dict, financials), ``compare``
    (compare_dict, comparison), ``ee`` (ee_analysis, ee_analysis_dict,
    analysis), ``package`` (package_summary), ``succession``
    (succession_summary, succession_summary_dict, summary), ``evidence``
    (evidence_export, evidence_export_dict, export), ``stress``
    (stress_report, stress_report_dict), ``backtest`` (backtest_dict),
    ``calibration`` (calibration_dict), ``methodology`` (metrics),
    ``generated_at``, ``opening_label``.
    """
    raw_kind = str(kind or "").strip().lower().replace("-", "_").replace(" ", "_")
    canonical = _KIND_ALIASES.get(raw_kind)
    if canonical is None:
        raise ValueError(
            f"Unknown report kind {kind!r}. Valid kinds are: {_VALID_KINDS}."
        )
    generated_at = _pick(sections, "generated_at", "generatedAt", "generated") or ""

    if canonical == "workforce":
        return workforce_planning_report(
            _pick(sections, "forecast", "forecast_result", "forecast_result_dict", "result", "forecast_dict"),
            _pick(sections, "financial", "financial_dict", "financials"),
            generated_at=generated_at,
            opening_label=str(_pick(sections, "opening_label", "dataset_label") or ""),
        )
    if canonical == "scenario":
        return scenario_comparison_report(
            _pick(sections, "compare", "compare_dict", "comparison", "scenario_comparison", "scenarios"),
            generated_at=generated_at,
        )
    if canonical == "ee":
        return ee_planning_report(
            _pick(sections, "ee", "ee_analysis", "ee_analysis_dict", "analysis"),
            _pick(sections, "package", "package_summary"),
            generated_at=generated_at,
        )
    if canonical == "succession":
        return succession_report(
            _pick(sections, "succession", "succession_summary", "succession_summary_dict", "summary"),
            generated_at=generated_at,
        )
    if canonical == "evidence":
        return evidence_summary_report(
            _pick(sections, "evidence", "evidence_export", "evidence_export_dict", "export"),
            generated_at=generated_at,
        )
    if canonical == "stress":
        return stress_report(
            _pick(sections, "stress", "stress_report", "stress_report_dict", "stress_dict"),
            generated_at=generated_at,
        )
    if canonical == "quality":
        return forecast_quality_report(
            _pick(sections, "backtest", "backtest_dict"),
            _pick(sections, "calibration", "calibration_dict"),
            turnover=sections.get("turnover"), simulation=sections.get("simulation"),
            generated_at=generated_at,
        )

    # full: concatenate whatever sections were supplied, with a TOC.
    toc_entries: list[tuple[str, str]] = []
    body_parts: list[str] = []

    if _has(sections, "forecast", "forecast_result", "forecast_result_dict", "result", "forecast_dict"):
        toc_entries.append(("ei-workforce", "Workforce planning"))
        body_parts.append(
            '<section class="ei-section" id="ei-workforce">'
            + _workforce_body(
                _pick(sections, "forecast", "forecast_result", "forecast_result_dict", "result", "forecast_dict"),
                _pick(sections, "financial", "financial_dict", "financials"),
                generated_at=generated_at,
                opening_label=str(_pick(sections, "opening_label", "dataset_label") or ""),
            )
            + "</section>"
        )

    def _add(anchor: str, toc_label: str, body: str) -> None:
        toc_entries.append((anchor, toc_label))
        body_parts.append(f'<section class="ei-section" id="{anchor}">{body}</section>')

    if _has(sections, "compare", "compare_dict", "comparison", "scenario_comparison", "scenarios"):
        _add(
            "ei-scenario",
            "Scenario comparison",
            _scenario_body(
                _pick(sections, "compare", "compare_dict", "comparison", "scenario_comparison", "scenarios"),
                generated_at=generated_at,
            ),
        )
    ee_payload = _pick(sections, "ee", "ee_analysis", "ee_analysis_dict", "analysis")
    if _has(sections, "ee", "ee_analysis", "ee_analysis_dict", "analysis"):
        _add("ei-ee", "Employment equity planning", _ee_body(ee_payload, _pick(sections, "package", "package_summary"), generated_at=generated_at))
    if _has(sections, "succession", "succession_summary", "succession_summary_dict", "summary"):
        _add(
            "ei-succession",
            "Succession planning",
            _succession_body(
                _pick(sections, "succession", "succession_summary", "succession_summary_dict", "summary"),
                generated_at=generated_at,
            ),
        )
    if _has(sections, "evidence", "evidence_export", "evidence_export_dict", "export"):
        _add(
            "ei-evidence",
            "Evidence summary",
            _evidence_body(
                _pick(sections, "evidence", "evidence_export", "evidence_export_dict", "export"),
                generated_at=generated_at,
            ),
        )
    if _has(sections, "stress", "stress_report", "stress_report_dict", "stress_dict"):
        _add(
            "ei-stress",
            "Stress test (HYPOTHETICAL)",
            _stress_body(
                _pick(sections, "stress", "stress_report", "stress_report_dict", "stress_dict"),
                generated_at=generated_at,
            ),
        )
    if _has(sections, "backtest", "backtest_dict", "calibration", "calibration_dict", "simulation", "turnover"):
        _add(
            "ei-quality",
            "Forecast quality",
            _quality_body(
                _pick(sections, "backtest", "backtest_dict"),
                _pick(sections, "calibration", "calibration_dict"),
                turnover=sections.get("turnover"), simulation=sections.get("simulation"),
                generated_at=generated_at,
            ),
        )
    if _has(sections, "methodology", "metrics"):
        _add(
            "ei-methodology",
            "Methodology appendix",
            _methodology_body(_pick(sections, "methodology", "metrics")),
        )

    toc = ""
    if toc_entries:
        items = "".join(
            f'<li><a href="#{anchor}">{_esc(label)}</a></li>' for anchor, label in toc_entries
        )
        toc = f'<nav class="ei-toc"><p>Contents</p><ul>{items}</ul></nav>'
    elif not body_parts:
        body_parts.append("<p>No report sections provided.</p>")

    ee_for_disclaimer = _to_dict(ee_payload) if ee_payload is not None else {}
    footer = (
        '<section class="ei-section" id="ei-disclaimers"><h2>Disclaimers</h2>'
        f'<div class="ei-disclaimer"><p>{_esc(_ee_disclaimer_text(ee_for_disclaimer))}</p>'
        f"<p>{_esc(EE_DISCLAIMER_SUPPLEMENT)}</p>"
        f"<p>{_esc(_evidence_disclaimer_text({}))}</p></div></section>"
        + _provenance(_pick(sections, "dataset_label", "opening_label") or "Equity Insights report", generated_at)
    )
    return (
        report_header("Equity Insights Executive Report", generated_at)
        + f'<main class="ei-report" id="ei-full">{toc}'
        + "".join(body_parts)
        + footer
        + "</main>"
    )
