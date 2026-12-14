"""EquityLens FastAPI application.

Thin adapter layer: Pydantic validation -> pure core engines -> JSON.
Engine imports are lazy/defensive so the app still boots (health,
methodology, homepage, scenario CRUD) if a teammate module lags; engine
endpoints then return 503 with a clear message instead of crashing.
No external/CDN assets: the UI is server-rendered Jinja2 + local
CSS/JS with hand-rolled canvas charts (works fully offline).
"""

from __future__ import annotations

import csv
import io
import importlib
import inspect
import json
import os
import shutil
import sqlite3
import uuid
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from typing import Annotated

from . import db as db_module

# Security helpers (Agent 8, v0.2) — defensive imports so the app still boots
# if equitylens.security is unavailable; fallbacks preserve v0.1 behaviour.
try:
    from equitylens.security.audit import audit_event as _security_audit_event
except Exception:  # pragma: no cover
    _security_audit_event = None  # type: ignore[assignment]
try:
    from equitylens.security.csv_guard import sanitize_cell as _sanitize_cell
except Exception:  # pragma: no cover
    _sanitize_cell = None  # type: ignore[assignment]
try:
    from equitylens.security.disclosure import DisclosureBudgetExceeded, QueryBudget
except Exception:  # pragma: no cover
    DisclosureBudgetExceeded = None  # type: ignore[assignment,misc]
    QueryBudget = None  # type: ignore[assignment,misc]
try:
    from equitylens.security.paths import join_within_base as _join_within_base
except Exception:  # pragma: no cover
    _join_within_base = None  # type: ignore[assignment]


def _audit_security(action: str, detail: dict) -> None:
    """Best-effort security audit (never logs payloads; detail is redacted
    downstream in equitylens.security.audit)."""
    if _security_audit_event is None:
        return
    try:
        _security_audit_event(db_module.get_db_path(), action, detail)
    except Exception:
        pass


init_db = db_module.init_db  # re-exported for tests/tooling convenience

BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = Path(__file__).resolve().parents[2]
REGULATORY_BASE_DIR = PROJECT_ROOT / "regulatory_packages"
# Monkeypatchable by tests (e.g. monkeypatch.setattr(main_mod, "BACKUP_DIR", tmp_path)).
BACKUP_DIR = PROJECT_ROOT / "data" / "backups"
VERSION = "0.1.0"

CountInt = Annotated[int, Field(ge=0)]
CountFloat = Annotated[float, Field(ge=0)]


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _jsonable(obj: Any) -> Any:
    """Convert engine objects (dataclasses, tuples keys, numpy-ish) to JSON-safe."""
    if obj is None or isinstance(obj, (str, int, bool)):
        return obj
    if isinstance(obj, float):
        # JSON cannot represent NaN/Infinity portably in strict contexts.
        if obj != obj or obj in (float("inf"), float("-inf")):
            return None
        return obj
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if isinstance(k, tuple):
                key = "->".join(str(p) for p in k)
            else:
                key = str(k)
            out[key] = _jsonable(v)
        return out
    if isinstance(obj, (list, tuple, set, frozenset)):
        return [_jsonable(v) for v in obj]
    if is_dataclass(obj) and not isinstance(obj, type):
        return _jsonable(asdict(obj))
    if hasattr(obj, "model_dump") and callable(obj.model_dump):
        try:
            return _jsonable(obj.model_dump())
        except Exception:
            pass
    if hasattr(obj, "item") and callable(getattr(obj, "item")):
        try:
            return _jsonable(obj.item())
        except Exception:
            pass
    if hasattr(obj, "__dict__"):
        return _jsonable(
            {k: v for k, v in vars(obj).items() if not k.startswith("_")}
        )
    return str(obj)


def _obj_to_dict(obj: Any) -> dict:
    if isinstance(obj, dict):
        return _jsonable(obj)
    converted = _jsonable(obj)
    if isinstance(converted, dict):
        return converted
    return {"value": converted}


def _load_engine(module_name: str):
    try:
        return importlib.import_module(module_name)
    except Exception as exc:  # ModuleNotFoundError or broken dependency
        raise HTTPException(
            status_code=503,
            detail=f"Engine module '{module_name}' unavailable: {exc}",
        ) from exc


def _filter_kwargs(func_or_cls, kwargs: dict) -> dict:
    """Keep only kwargs accepted by callable (unless it has **kwargs)."""
    try:
        sig = inspect.signature(func_or_cls)
    except (TypeError, ValueError):
        return dict(kwargs)
    params = sig.parameters
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return dict(kwargs)
    return {k: v for k, v in kwargs.items() if k in params}


def _construct(cls, kwargs: dict, positional_order: tuple[str, ...] = ()):
    """Construct a dataclass/model tolerating minor signature differences."""
    filtered = _filter_kwargs(cls, kwargs)
    try:
        return cls(**filtered)
    except TypeError:
        # Fallback: positional construction in contract order.
        args = [kwargs[name] for name in positional_order if name in kwargs]
        return cls(*args)


def _call_adaptive(func, primary_args=(), primary_kwargs=None, fallbacks=None):
    """Call func with primary args; on TypeError (signature mismatch) try fallbacks.

    Non-TypeError exceptions (e.g. engine ValueError) propagate unchanged.
    """
    primary_kwargs = primary_kwargs or {}
    try:
        return func(*primary_args, **primary_kwargs)
    except TypeError:
        last_exc = None
        for args, kwargs in (fallbacks or []):
            try:
                return func(*args, **kwargs)
            except TypeError as exc:  # signature mismatch again
                last_exc = exc
                continue
        raise last_exc  # type: ignore[misc]


def _registry_base_dir_str() -> str:
    return str(REGULATORY_BASE_DIR)


def _num(value: Any, default: float = 0.0) -> float:
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _int_if_integral(v: Any):
    f = _num(v)
    return int(f) if float(f).is_integer() else f


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class PromotionIn(BaseModel):
    from_level: str = Field(min_length=1)
    to_level: str = Field(min_length=1)
    count: CountFloat = 0.0


class PeriodIn(BaseModel):
    voluntary_turnover_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    involuntary_turnover_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    retirement_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    recruitment_by_level: dict[str, CountFloat] = Field(default_factory=dict)
    promotions: list[PromotionIn] = Field(default_factory=list)


class ForecastIn(BaseModel):
    opening_by_level: dict[str, CountInt] = Field(default_factory=dict)
    periods: list[PeriodIn] = Field(default_factory=list)


class FinancialAssumptionsIn(BaseModel):
    salary_by_level: dict[str, CountFloat] = Field(default_factory=dict)
    recruitment_cost_per_hire: float = Field(default=0.0, ge=0.0)
    onboarding_cost_per_hire: float = Field(default=0.0, ge=0.0)
    training_cost_per_employee: float = Field(default=0.0, ge=0.0)
    replacement_cost_per_exit: float = Field(default=0.0, ge=0.0)
    inflation_rate_per_period: float = Field(default=0.0, ge=-1.0, le=10.0)
    currency: str = "ZAR"


class FinancialsIn(BaseModel):
    opening_by_level: dict[str, CountInt] = Field(default_factory=dict)
    periods: list[PeriodIn] = Field(default_factory=list)
    financial_assumptions: FinancialAssumptionsIn = Field(
        default_factory=FinancialAssumptionsIn
    )


class ConstraintsIn(BaseModel):
    max_recruitment_per_period: Optional[float] = Field(default=None, ge=0.0)
    max_promotions_per_period: Optional[float] = Field(default=None, ge=0.0)
    max_budget_per_period: Optional[float] = Field(default=None, ge=0.0)
    min_total_headcount: Optional[int] = Field(default=None, ge=0)
    max_total_headcount: Optional[int] = Field(default=None, ge=0)
    training_capacity_per_period: Optional[float] = Field(default=None, ge=0.0)


class FeasibilityIn(BaseModel):
    opening_by_level: dict[str, CountInt] = Field(default_factory=dict)
    periods: list[PeriodIn] = Field(default_factory=list)
    constraints: ConstraintsIn = Field(default_factory=ConstraintsIn)
    financial_assumptions: Optional[FinancialAssumptionsIn] = None


class SimulateIn(BaseModel):
    opening_by_level: dict[str, CountInt] = Field(default_factory=dict)
    assumptions: PeriodIn = Field(default_factory=PeriodIn)
    n_sims: int = Field(default=500, ge=1, le=10000)
    seed: int = 42
    n_periods: int = Field(default=12, ge=1, le=120)
    target_total: Optional[CountInt] = None
    turnover_sd: Optional[float] = Field(default=None, ge=0.0)
    recruitment_sd_fraction: Optional[float] = Field(default=None, ge=0.0)
    # v0.2 teammate SimulationConfig extensions: passed through when
    # present in the request; dropped by _filter_kwargs if the installed
    # config class does not (yet) accept them.
    recruitment_distribution: Optional[Any] = None
    stochastic_promotions: Optional[Any] = None
    promotion_sd_fraction: Optional[float] = Field(default=None, ge=0.0)
    negbin_dispersion: Optional[float] = Field(default=None, ge=0.0)


class CompareIn(BaseModel):
    opening_by_level: dict[str, CountInt] = Field(default_factory=dict)
    base_recruitment_by_level: dict[str, CountFloat] = Field(default_factory=dict)
    scenario_names: list[str] = Field(default_factory=list, min_length=1)
    n_periods: int = Field(default=12, ge=1, le=120)


class ScenarioSaveIn(BaseModel):
    name: str = Field(min_length=1)
    payload: Any = None


class EEAnalysisIn(BaseModel):
    sector: str = ""
    representation: dict[str, dict[str, CountInt]] = Field(default_factory=dict)
    small_group_threshold: int = Field(default=5, ge=0, le=100000)


# --- v0.2: data import / datasets -------------------------------------------

class DataPreviewIn(BaseModel):
    csv_text: str = ""
    kind: str = "workforce"


class DataImportIn(BaseModel):
    csv_text: str = ""
    name: str = Field(min_length=1)
    kind: str = "workforce"
    commit: bool = True


class DataCompareIn(BaseModel):
    a: Optional[Any] = None
    b: Optional[Any] = None
    name_a: Optional[str] = None
    name_b: Optional[str] = None
    dataset_a: Optional[str] = None
    dataset_b: Optional[str] = None


# --- v0.2: backup / restore ---------------------------------------------------

class BackupIn(BaseModel):
    filename: Optional[str] = None


class RestoreIn(BaseModel):
    filename: str = Field(min_length=1)


# --- v0.2: succession ---------------------------------------------------------

class SuccessionIn(BaseModel):
    opening_by_level: dict[str, CountInt] = Field(default_factory=dict)
    periods: list[PeriodIn] = Field(default_factory=list)
    config: dict[str, Any] = Field(default_factory=dict)
    financial_assumptions: Optional[Any] = None


# --- v0.2: evidence -----------------------------------------------------------

class EvidenceCreateIn(BaseModel):
    title: str = Field(min_length=1)
    category: str = Field(min_length=1)
    description: str = ""
    source_ref: Optional[str] = None
    scenario_name: Optional[str] = None
    review_due: Optional[str] = None
    author_role: Optional[str] = None


class EvidenceStatusIn(BaseModel):
    status: str = Field(min_length=1)
    author_role: Optional[str] = None


class EvidenceNoteIn(BaseModel):
    note: str = ""
    text: Optional[str] = None
    content: Optional[str] = None
    author_role: Optional[str] = None


class EvidenceExpireIn(BaseModel):
    today: Optional[str] = None


# ---------------------------------------------------------------------------
# Engine adapters
# ---------------------------------------------------------------------------

def _periods_to_engine(workforce_mod, periods: list[PeriodIn]):
    """Convert validated PeriodIn list to PeriodAssumptions list."""
    cls = getattr(workforce_mod, "PeriodAssumptions", None)
    if cls is None:
        raise HTTPException(status_code=503, detail="PeriodAssumptions unavailable")
    out = []
    for p in periods:
        promotions: dict[tuple, float] = {}
        for promo in p.promotions:
            if promo.from_level == promo.to_level:
                raise ValueError(
                    f"Invalid promotion: from_level and to_level must differ "
                    f"(both '{promo.from_level}')"
                )
            key = (promo.from_level, promo.to_level)
            promotions[key] = promotions.get(key, 0.0) + _num(promo.count)
        recruitment = {
            k: _int_if_integral(v) for k, v in (p.recruitment_by_level or {}).items()
        }
        kwargs = {
            "voluntary_turnover_rate": float(p.voluntary_turnover_rate),
            "involuntary_turnover_rate": float(p.involuntary_turnover_rate),
            "retirement_rate": float(p.retirement_rate),
            "recruitment_by_level": recruitment,
            "promotions": promotions,
        }
        out.append(
            _construct(
                cls,
                kwargs,
                positional_order=(
                    "voluntary_turnover_rate",
                    "involuntary_turnover_rate",
                    "retirement_rate",
                    "recruitment_by_level",
                    "promotions",
                ),
            )
        )
    return out


def _single_period_to_engine(workforce_mod, p: PeriodIn):
    return _periods_to_engine(workforce_mod, [p])[0]


def _opening_dict(opening: dict) -> dict:
    return {str(k): _int_if_integral(v) for k, v in (opening or {}).items()}


def _run_forecast(opening: dict, periods_in: list[PeriodIn]):
    """Returns (workforce_module, result_or_None, records, closing_by_level, closing_total, reconciled)."""
    workforce_mod = _load_engine("equitylens.core.workforce")
    forecast = getattr(workforce_mod, "forecast_workforce", None)
    if forecast is None:
        raise HTTPException(status_code=503, detail="forecast_workforce unavailable")
    try:
        engine_periods = _periods_to_engine(workforce_mod, periods_in)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    opening_dict = _opening_dict(opening)
    try:
        result = _call_adaptive(
            forecast,
            primary_args=(opening_dict, engine_periods),
            fallbacks=[
                ((), {"opening": opening_dict, "periods": engine_periods}),
                ((), {"opening_by_level": opening_dict, "periods": engine_periods}),
            ],
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    records_raw = getattr(result, "records", None)
    if records_raw is None and isinstance(result, dict):
        records_raw = result.get("records", [])
    records = [_obj_to_dict(r) for r in (records_raw or [])]

    if records:
        last = records[-1]
        closing_by_level = last.get("closing_by_level") or {}
        if "closing_total" in last and last.get("closing_total") is not None:
            closing_total = last.get("closing_total")
        elif isinstance(closing_by_level, dict):
            closing_total = sum(_num(v) for v in closing_by_level.values())
        else:
            closing_total = 0
    else:
        closing_by_level = dict(opening_dict)
        closing_total = sum(_num(v) for v in opening_dict.values())

    reconciled = None
    reconcile_fn = getattr(workforce_mod, "reconcile", None)
    if callable(reconcile_fn):
        try:
            reconciled = bool(reconcile_fn(result))
        except Exception:
            reconciled = None
    if reconciled is None:
        # Fallback arithmetic check on serialized records.
        reconciled = True
        prev_closing = dict(opening_dict)
        for rec in records:
            opening_total = rec.get("opening_total")
            if opening_total is not None and abs(_num(opening_total) - sum(_num(v) for v in prev_closing.values())) > 1e-6:
                reconciled = False
                break
            cb = rec.get("closing_by_level") or {}
            if isinstance(cb, dict) and cb:
                prev_closing = cb
    return workforce_mod, result, records, closing_by_level, closing_total, bool(reconciled)


def _financial_assumptions_to_engine(mod, fa: FinancialAssumptionsIn):
    cls = getattr(mod, "FinancialAssumptions", None)
    if cls is None:
        raise HTTPException(status_code=503, detail="FinancialAssumptions unavailable")
    kwargs = {
        "salary_by_level": {str(k): _num(v) for k, v in (fa.salary_by_level or {}).items()},
        "recruitment_cost_per_hire": _num(fa.recruitment_cost_per_hire),
        "onboarding_cost_per_hire": _num(fa.onboarding_cost_per_hire),
        "training_cost_per_employee": _num(fa.training_cost_per_employee),
        "replacement_cost_per_exit": _num(fa.replacement_cost_per_exit),
        "inflation_rate_per_period": _num(fa.inflation_rate_per_period),
        "currency": fa.currency or "ZAR",
    }
    return _construct(
        cls,
        kwargs,
        positional_order=(
            "salary_by_level",
            "recruitment_cost_per_hire",
            "onboarding_cost_per_hire",
            "training_cost_per_employee",
            "replacement_cost_per_exit",
            "inflation_rate_per_period",
            "currency",
        ),
    )


def _run_financials(opening, periods_in, fa: FinancialAssumptionsIn):
    mod = _load_engine("equitylens.core.financial")
    project = getattr(mod, "project_financials", None)
    if project is None:
        raise HTTPException(status_code=503, detail="project_financials unavailable")
    _wf, result, records, closing_by_level, closing_total, reconciled = _run_forecast(
        opening, periods_in
    )
    fa_engine = _financial_assumptions_to_engine(mod, fa)
    try:
        fin = _call_adaptive(
            project,
            primary_args=(result, fa_engine),
            fallbacks=[
                ((), {"result": result, "assumptions": fa_engine}),
                ((), {"forecast_result": result, "assumptions": fa_engine}),
            ],
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    fin_dict = _obj_to_dict(fin)
    periods_out = fin_dict.get("periods") or []
    total_cost = fin_dict.get("total_cost", fin_dict.get("total"))
    if total_cost is None and isinstance(periods_out, list):
        total_cost = sum(_num(p.get("total")) for p in periods_out if isinstance(p, dict))
    currency = fin_dict.get("currency") or fa.currency or "ZAR"
    return {
        "periods": periods_out,
        "total_cost": total_cost,
        "total": total_cost,
        "currency": currency,
        "closing_by_level": closing_by_level,
        "closing_total": closing_total,
        "reconciled": reconciled,
    }, fin, result


def _build_scenario_periods(scenarios_mod, name, opening, base_recruitment, n_periods):
    build = getattr(scenarios_mod, "build_scenario", None)
    if build is None:
        raise HTTPException(status_code=503, detail="build_scenario unavailable")
    opening_dict = _opening_dict(opening)
    recruitment = {str(k): _int_if_integral(v) for k, v in (base_recruitment or {}).items()}
    # Clean contract call first: build_scenario(name, opening,
    # base_recruitment_by_level, ..., n_periods=12). Extra alias kwargs are
    # only a fallback for signature variants, because builders with
    # **overrides reject unknown keys for the "custom" scenario.
    attempts = [
        ((name, opening_dict, recruitment), {"n_periods": int(n_periods)}),
        ((name, opening_dict, recruitment, int(n_periods)), {}),
        ((name, opening_dict, recruitment), {}),
    ]
    candidate_kwargs = {
        "name": name,
        "scenario_name": name,
        "opening": opening_dict,
        "opening_by_level": opening_dict,
        "base_recruitment_by_level": recruitment,
        "base_recruitment": recruitment,
        "recruitment_by_level": recruitment,
        "n_periods": int(n_periods),
        "periods": int(n_periods),
    }
    filtered = _filter_kwargs(build, candidate_kwargs)
    if filtered:
        attempts.append(((), filtered))
    last_type_error = None
    for args in attempts:
        a, kw = args
        try:
            return build(*a, **kw)
        except TypeError as exc:
            last_type_error = exc
            continue
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    raise HTTPException(
        status_code=503,
        detail=f"build_scenario could not be called with supported signatures: {last_type_error}",
    )


# ---------------------------------------------------------------------------
# Methodology content
# ---------------------------------------------------------------------------

_METHODOLOGY_VERSION = "1.0.0"
_DATASET_VERSION = "synthetic-v1"

METHODOLOGY: dict[str, dict] = {
    "closing_headcount": {
        "definition": "Headcount at the end of a period, by occupational level and in total, after exits, promotions and hires.",
        "formula": "closing(level) = opening(level) - exits(level) - promotions_out(level) + promotions_in(level) + hires(level)",
        "inputs": "Opening headcount by level; voluntary/involuntary/retirement rates; recruitment by level; promotions list.",
        "denominator": "Not applicable (absolute headcount). Opening headcount is the base for exit rates.",
        "assumptions": "Promotions are applied from the post-exit pool and only move people between levels (net zero on total). Rates are fractions of opening headcount for the chosen period length.",
        "methodology_version": _METHODOLOGY_VERSION,
        "dataset_version": _DATASET_VERSION,
        "limitations": "Aggregate flows only; no individual-level modelling. Periodicity (monthly/quarterly/annual) is the caller's choice and rates must match it.",
        "interpretation": "Compare closing totals across periods/scenarios to judge growth, contraction or stability. Always check reconciliation.",
    },
    "voluntary_turnover_rate": {
        "definition": "Fraction of opening headcount expected to leave voluntarily in a period.",
        "formula": "voluntary_exits(level) = opening(level) * voluntary_turnover_rate",
        "inputs": "voluntary_turnover_rate per period (0..1); opening headcount by level.",
        "denominator": "Opening headcount in the level/period.",
        "assumptions": "Rate is uniform within a level for the period; sum of voluntary + involuntary + retirement rates must be <= 1.",
        "methodology_version": _METHODOLOGY_VERSION,
        "dataset_version": _DATASET_VERSION,
        "limitations": "Deterministic expected value in the base forecast; Monte Carlo varies it. No tenure/cohort differentiation.",
        "interpretation": "Higher values imply more replacement hiring needed to hold headcount; combined with replacement cost it drives financial pressure.",
    },
    "representation_share": {
        "definition": "Share of headcount in a level (or overall) belonging to a group, as a fraction 0..1.",
        "formula": "representation_share(group, level) = count(group, level) / total(level)",
        "inputs": "Aggregate counts by level and group (never individual records).",
        "denominator": "Total headcount in the same level (or overall total for an overall share). Zero denominator yields 0.0 with the limitation noted.",
        "assumptions": "Groups within a level are mutually exclusive for the analysis; small groups below the suppression threshold are withheld.",
        "methodology_version": _METHODOLOGY_VERSION,
        "dataset_version": _DATASET_VERSION,
        "limitations": "Descriptive only. Small-group suppression (default 5) means some shares are not shown. Never a legal finding.",
        "interpretation": "Compare shares across levels to see distribution; compare with published package targets via representation_gap where a verified target exists.",
    },
    "representation_gap": {
        "definition": "Difference between a group's representation share in a level and the target share from the active regulatory package, where one exists.",
        "formula": "representation_gap = representation_share - target_percent / 100",
        "inputs": "Aggregate representation shares; target_percent per level/group/sector from the activated regulatory package (data, not code).",
        "denominator": "Target is a percentage of the same level denominator as the share.",
        "assumptions": "Only computed when an active, activation-ready package supplies a matching target; otherwise status is insufficient_information.",
        "methodology_version": _METHODOLOGY_VERSION,
        "dataset_version": _DATASET_VERSION,
        "limitations": "Missing targets are never treated as 0. Targets are only as reliable as their verification_status in the package. This is not a determination of legal compliance.",
        "interpretation": "Positive gap: share above target. Negative gap: share below target. Descriptive planning signal only.",
    },
    "remuneration_projection": {
        "definition": "Projected remuneration cost per period using closing headcount, salary by level and per-period inflation, plus recruitment, onboarding, training and replacement costs.",
        "formula": "remuneration(period) = sum_level closing(level, period) * salary(level) * (1 + inflation)^period_index",
        "inputs": "Closing headcount by level; salary_by_level; inflation_rate_per_period; cost-per-hire/employee/exit assumptions; currency (default ZAR).",
        "denominator": "Not applicable (currency amount). Salaries are period-0 prices inflated per period.",
        "assumptions": "Flat salary per level; training charged per closing employee; replacement charged per exit. All assumptions are editable inputs.",
        "methodology_version": _METHODOLOGY_VERSION,
        "dataset_version": _DATASET_VERSION,
        "limitations": "No grade/step progression, overtime, benefits mix or productivity effects unless encoded by the caller.",
        "interpretation": "Use total_cost and per-period breakdown to test budget feasibility; compare scenarios on the same assumptions.",
    },
    "monte_carlo_p50": {
        "definition": "Median (50th percentile) closing total headcount across simulated futures for a period.",
        "formula": "p50(period) = median over simulations of closing_total(period); exits ~ Binomial(opening, perturbed rate), recruitment ~ Normal(base, sd)",
        "inputs": "Base period assumptions; SimulationConfig (n_sims, seed, turnover_sd, recruitment_sd_fraction, n_periods); opening headcount.",
        "denominator": "Percentiles are taken over the simulation distribution for that period.",
        "assumptions": "Exit rates perturbed (Gaussian, clipped, rescaled if components sum > 1); recruitment Gaussian rounded and floored at 0; promotions deterministic. Same seed reproduces identical output.",
        "methodology_version": _METHODOLOGY_VERSION,
        "dataset_version": _DATASET_VERSION,
        "limitations": "Modelled probabilities are not empirically validated predictions. Gaussian recruitment ignores seasonality/regimes unless encoded per period. Hard caps: 10,000 sims, 120 periods.",
        "interpretation": "Read P5-P95 as an uncertainty band around P50, not a confidence interval on a known truth. probability_at_least complements it for a target.",
    },
    "feasibility_status": {
        "definition": "Overall assessment of a forecast against supplied constraints: feasible, conditionally_feasible, infeasible, or insufficient_information, with binding constraints named.",
        "formula": "Hard checks per period: recruitment <= cap; promotions <= cap; budget <= cap; min <= total headcount <= max; promotion training demand <= training capacity. Any failure -> infeasible.",
        "inputs": "Forecast result; FeasibilityConstraints (all optional); optional financial projection for budget checks.",
        "denominator": "Not applicable (rule-based checks per period).",
        "assumptions": "Only supplied dimensions are checked. Promotion training demand is proxied by promotion counts.",
        "methodology_version": _METHODOLOGY_VERSION,
        "dataset_version": _DATASET_VERSION,
        "limitations": "Missing dimensions yield conditionally_feasible (or insufficient_information if nothing is supplied) rather than a pass. Checks are only as good as the supplied caps and financial assumptions.",
        "interpretation": "feasible: all six dimensions supplied and passing. conditionally_feasible: passing on supplied dimensions only. infeasible: at least one binding constraint fails - see explanations.",
    },
}


# ---------------------------------------------------------------------------
# EE analysis helpers
# ---------------------------------------------------------------------------

EE_DISCLAIMER = (
    "Descriptive aggregate analysis only. This does not determine legal "
    "compliance and must not be used for individual selection, ranking, "
    "dismissal or proxy inference."
)


def _norm_text(v: Any) -> str:
    return str(v or "").strip().lower()


def _percent_from_bare(v: Any) -> float:
    f = _num(v)
    if 0 < f <= 1:
        return f * 100.0
    return f


def _extract_targets(pkg: Any, sector: str):
    """Return (targets[level][group]=percent, ready, reason, sector_mismatch)."""
    if pkg is None:
        return {}, False, "no active regulatory package", False
    pkg_dict = _obj_to_dict(pkg)
    if not pkg_dict:
        return {}, False, "active package is empty", False

    # Activation readiness.
    ready_explicit = None
    containers = [pkg_dict]
    for key in ("metadata", "package", "summary"):
        sub = pkg_dict.get(key)
        if isinstance(sub, dict):
            containers.append(sub)
    for c in containers:
        if "activation_ready" in c:
            ready_explicit = bool(c.get("activation_ready"))
            break
        if "ready" in c:
            ready_explicit = bool(c.get("ready"))
            break
    status_val = _norm_text(pkg_dict.get("status"))
    if ready_explicit is False:
        return {}, False, "active package is not activation_ready", False
    if ready_explicit is None and status_val in {"incomplete", "draft", "not_ready", "pending"}:
        return {}, False, f"active package status is '{status_val}' (not activation_ready)", False

    pkg_sector = pkg_dict.get("sector")
    sector_mismatch = False
    if pkg_sector and sector and _norm_text(pkg_sector) != _norm_text(sector):
        sector_mismatch = True

    targets: dict[str, dict[str, float]] = {}
    found_sector_mismatch = False

    def register(level, group, percent):
        if level is None or group is None or percent is None:
            return
        targets.setdefault(str(level), {})[str(group)] = _num(percent)

    def parse_container(container: Any):
        if not isinstance(container, dict):
            return
        for lvl, by_group in container.items():
            if isinstance(by_group, dict):
                # level -> group -> {target_percent...} or number
                if any(k in by_group for k in ("target_percent", "target", "percent")):
                    continue  # handled as leaf elsewhere
                for grp, val in by_group.items():
                    if isinstance(val, (int, float)):
                        register(lvl, grp, _percent_from_bare(val))
                    elif isinstance(val, dict):
                        tp = val.get("target_percent", val.get("target", val.get("percent")))
                        if tp is not None:
                            register(lvl, grp, _num(tp))
            # else: not a level->group map

    def walk(node: Any):
        nonlocal found_sector_mismatch
        if isinstance(node, dict):
            # Leaf target record: {sector, occupational_level|level, group, target_percent}
            level = node.get("occupational_level", node.get("level"))
            group = node.get("group", node.get("demographic_group"))
            tp = node.get("target_percent", node.get("target"))
            if level is not None and group is not None and tp is not None:
                t_sector = node.get("sector")
                if t_sector and sector and _norm_text(t_sector) != _norm_text(sector):
                    found_sector_mismatch = True
                    return
                register(level, group, _num(tp))
                return
            for key in ("targets", "representation_targets", "sectoral_targets", "target_percents", "quotas"):
                if key in node:
                    val = node[key]
                    if isinstance(val, list):
                        for item in val:
                            walk(item)
                    elif isinstance(val, dict):
                        parse_container(val)
            for key, val in node.items():
                if key in ("targets", "representation_targets", "sectoral_targets", "target_percents", "quotas"):
                    continue
                if isinstance(val, (dict, list)):
                    walk(val)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(pkg_dict)
    if sector_mismatch:
        return targets, False, "active package sector does not match requested sector", True
    if found_sector_mismatch and not targets:
        return targets, False, "no targets for requested sector in active package", True
    if ready_explicit is None:
        # An activated package with targets is treated as ready; without
        # targets we cannot compute gaps either way.
        ready = bool(targets)
        reason = "" if ready else "no usable targets in active package"
        return targets, ready, reason, False
    return targets, ready_explicit, ("" if ready_explicit else "active package is not activation_ready"), False


def _get_active_package_raw():
    reg = _load_engine("equitylens.regulatory.registry")
    fn = getattr(reg, "get_active_package", None) or getattr(reg, "get_active", None)
    if fn is None:
        raise HTTPException(status_code=503, detail="regulatory registry unavailable")
    return _call_adaptive(
        fn,
        primary_args=(REGULATORY_BASE_DIR,),
        fallbacks=[((str(REGULATORY_BASE_DIR),), {}), ((), {})],
    )


# ---------------------------------------------------------------------------
# v0.2 helpers: dataio / backup / succession / evidence (teammate modules)
# All teammate imports are lazy/defensive: a missing module yields 503 with
# a clear message (except backup/db-status, which have a small local
# fallback implemented here so the endpoints still work before Agent 3's
# backup module lands; when that module is present it is used first).
# ---------------------------------------------------------------------------

EVIDENCE_REPORT_DISCLAIMER = (
    "Evidence completeness and this report are descriptive planning "
    "information only. They do not determine legal compliance and must "
    "not be used for individual selection, ranking, dismissal or proxy "
    "inference."
)


def _report_to_dict(obj: Any) -> dict:
    if isinstance(obj, dict):
        return _jsonable(obj)
    if isinstance(obj, str):
        return {"report": obj, "text": obj}
    if obj is None:
        return {}
    converted = _jsonable(obj)
    if isinstance(converted, dict):
        return converted
    return {"value": converted}


def _backup_dir_path() -> Path:
    # Reads the module global each call so tests can monkeypatch BACKUP_DIR.
    return Path(BACKUP_DIR)


def _validate_backup_filename(filename: Any, *, required: bool = True) -> str:
    """Basename-only validation for backup/restore filenames (400 on abuse)."""
    name = str(filename or "").strip()
    if not name:
        if required:
            raise HTTPException(status_code=400, detail="filename is required")
        return ""
    if (
        "/" in name
        or "\\" in name
        or name in (".", "..")
        or Path(name).name != name
        or os.path.isabs(name)
    ):
        raise HTTPException(
            status_code=400,
            detail="filename must be a basename only (no directories or path separators)",
        )
    return name


def _get_db_path() -> Path:
    fn = getattr(db_module, "get_db_path", None)
    if callable(fn):
        try:
            return Path(fn())
        except Exception:
            pass
    env = os.environ.get("EQUITYLENS_DB")
    if env:
        return Path(env)
    return Path(db_module.DB_PATH)


def _local_db_status() -> dict:
    """Fallback db status when Agent 3's database_status() is not yet present."""
    path = _get_db_path()
    exists = path.exists()
    size = path.stat().st_size if exists else 0
    tables: list[str] = []
    schema_version_val: Any = None
    scenarios_count = None
    if exists:
        try:
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            try:
                rows = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
                ).fetchall()
                tables = [str(r[0]) for r in rows]
                try:
                    uv = conn.execute("PRAGMA user_version").fetchone()
                    if uv and uv[0]:
                        schema_version_val = int(uv[0])
                except sqlite3.Error:
                    pass
                if "scenarios" in tables:
                    try:
                        scenarios_count = int(
                            conn.execute("SELECT COUNT(*) FROM scenarios").fetchone()[0]
                        )
                    except sqlite3.Error:
                        scenarios_count = None
            finally:
                conn.close()
        except sqlite3.Error:
            pass
    fn = getattr(db_module, "schema_version", None)
    if callable(fn):
        try:
            schema_version_val = fn()
        except Exception:
            pass
    if schema_version_val is None:
        schema_version_val = 1 if exists else None
    return {
        "path": str(path),
        "database_path": str(path),
        "db_path": str(path),
        "exists": bool(exists),
        "size_bytes": int(size),
        "schema_version": schema_version_val,
        "version": schema_version_val,
        "tables": tables,
        "scenarios_count": scenarios_count,
    }


def _enrich_db_status(status: dict) -> dict:
    out = dict(status) if isinstance(status, dict) else {"value": _jsonable(status)}
    path_val = (
        out.get("path") or out.get("database_path") or out.get("db_path")
        or out.get("database") or str(_get_db_path())
    )
    out.setdefault("path", path_val)
    out.setdefault("database_path", path_val)
    out.setdefault("db_path", path_val)
    schema_v = out.get("schema_version", out.get("version"))
    if schema_v is not None:
        out.setdefault("schema_version", schema_v)
        out.setdefault("version", schema_v)
    else:
        local = _local_db_status()
        out.setdefault("schema_version", local.get("schema_version"))
        out.setdefault("version", local.get("version"))
        out.setdefault("tables", local.get("tables", []))
    if "exists" not in out:
        try:
            out["exists"] = Path(str(path_val)).exists()
        except Exception:
            out["exists"] = False
    if "size_bytes" not in out:
        try:
            p = Path(str(path_val))
            out["size_bytes"] = p.stat().st_size if p.exists() else 0
        except Exception:
            out["size_bytes"] = 0
    return out


def _load_backup_module():
    try:
        return importlib.import_module("equitylens.app.backup")
    except Exception:
        return None


def _normalize_verify(result: Any, path: Path) -> dict:
    if isinstance(result, bool):
        return {"verified": result, "valid": result, "ok": result}
    if isinstance(result, dict):
        out = _jsonable(result)
        verdict = None
        for key in ("verified", "valid", "ok", "is_valid", "integrity_ok", "passed"):
            if key in out:
                verdict = bool(out[key])
                break
        if verdict is None and "integrity_check" in out:
            verdict = str(out["integrity_check"]).lower() == "ok"
        if verdict is not None:
            out.setdefault("verified", verdict)
            out.setdefault("valid", verdict)
            out.setdefault("ok", verdict)
        return out
    if result is None:
        return {"verified": False, "valid": False, "ok": False}
    text = str(result)
    verdict = text.strip().lower() in ("ok", "true", "valid", "verified")
    return {"verified": verdict, "valid": verdict, "ok": verdict, "integrity_check": text}


def _verify_backup_local(path: Path) -> dict:
    if not path.exists():
        return {"verified": False, "valid": False, "ok": False, "error": "backup file not found"}
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            row = conn.execute("PRAGMA integrity_check").fetchone()
            check = str(row[0]) if row else ""
            tables = [
                str(r[0])
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
                ).fetchall()
            ]
        finally:
            conn.close()
    except sqlite3.Error as exc:
        return {"verified": False, "valid": False, "ok": False,
                "integrity_check": "error", "error": str(exc)}
    ok = check.lower() == "ok"
    return {"verified": ok, "valid": ok, "ok": ok,
            "integrity_check": check, "tables": tables}


def _verify_backup(path: Path) -> dict:
    mod = _load_backup_module()
    fn = getattr(mod, "verify_backup", None) if mod is not None else None
    if callable(fn):
        try:
            result = _call_adaptive(
                fn,
                primary_args=(str(path),),
                fallbacks=[((path,), {}), ((), {"path": str(path)}), ((), {"backup_path": str(path)})],
            )
            return _normalize_verify(result, path)
        except Exception:
            pass  # fall through to local verification
    return _verify_backup_local(path)


def _backup_create_local(dest: Path, src: Path) -> dict:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not src.exists():
        try:
            db_module.init_db()
        except Exception:
            pass
    src_conn = sqlite3.connect(str(src))
    try:
        dest_conn = sqlite3.connect(str(dest))
        try:
            src_conn.backup(dest_conn)
        finally:
            dest_conn.close()
    finally:
        src_conn.close()
    verify = _verify_backup_local(dest)
    return {
        "path": str(dest),
        "filename": dest.name,
        "backup_path": str(dest),
        "size_bytes": dest.stat().st_size if dest.exists() else 0,
        **verify,
    }


def _restore_local(src: Path, dest_db: Path) -> dict:
    dest_db.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest_db.with_name(dest_db.name + ".restore-tmp")
    # Copy via the sqlite backup API into a temp file, then replace.
    src_conn = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    try:
        if tmp.exists():
            tmp.unlink()
        tmp_conn = sqlite3.connect(str(tmp))
        try:
            src_conn.backup(tmp_conn)
        finally:
            tmp_conn.close()
    finally:
        src_conn.close()
    for suffix in ("-wal", "-shm"):
        wal = Path(str(dest_db) + suffix)
        if wal.exists():
            wal.unlink()
    os.replace(str(tmp), str(dest_db))
    return {"restored": True, "path": str(dest_db), "filename": src.name}


def _normalize_data_kind(kind: Any) -> str:
    """Map UI/short kind aliases to the dataio importer's canonical kinds.

    The dataio layer (Agent 4) uses ``workforce_snapshot`` /
    ``workforce_movements``; the UI and early API drafts used the short
    forms ``workforce`` / ``movements``. Accept both. Unknown kinds are
    passed through untouched so the importer raises its own 422.
    """
    raw = str(kind or "").strip().lower().replace("-", "_")
    aliases = {
        "workforce": "workforce_snapshot",
        "snapshot": "workforce_snapshot",
        "workforce_snapshot": "workforce_snapshot",
        "movements": "workforce_movements",
        "movement": "workforce_movements",
        "workforce_movements": "workforce_movements",
        "workforce_movement": "workforce_movements",
    }
    return aliases.get(raw, str(kind or "workforce_snapshot"))


def _load_dataio_importers():
    return _load_engine("equitylens.dataio.importers")


def _load_dataio_templates():
    return _load_engine("equitylens.dataio.templates")


def _extract_dataset_payload(record: Any) -> Any:
    d = _report_to_dict(record) if not isinstance(record, (str, int, float, bool, list)) else record
    if isinstance(d, dict) and "payload" in d:
        return d["payload"]
    return d


def _dataset_record_to_dict(record: Any, name: Optional[str] = None) -> dict:
    d = _report_to_dict(record)
    # A bare payload dict (no envelope) still gets a name when we have one.
    if name and "name" not in d:
        return {"name": name, "payload": d, **{k: v for k, v in d.items() if k != "name"}}
    if "payload" not in d and d:
        out = {"name": name or d.get("name"), "payload": d}
        out.update(d)
        return out
    return d


def _get_dataset_record(name: str):
    """Try dataio first, then Agent 3's db.get_dataset fallback. None if absent."""
    # dataio
    try:
        mod = _load_dataio_importers()
    except HTTPException:
        mod = None
    if mod is not None:
        fn = getattr(mod, "get_dataset", None)
        if callable(fn):
            try:
                rec = _call_adaptive(
                    fn,
                    primary_args=(str(name),),
                    fallbacks=[((), {"name": str(name)}), ((), {"dataset_name": str(name)})],
                )
            except (KeyError, FileNotFoundError, LookupError):
                return None
            except HTTPException:
                raise
            except Exception:
                rec = None
            if rec is not None:
                return rec
            # dataio answered None -> not found (do not mask with db fallback
            # unless the db actually has it under the same name).
    fn2 = getattr(db_module, "get_dataset", None)
    if callable(fn2):
        try:
            rec2 = fn2(str(name))
        except Exception:
            rec2 = None
        if rec2 is not None:
            return rec2
        return None
    if mod is None:
        raise HTTPException(
            status_code=503,
            detail="Dataset module 'equitylens.dataio.importers' unavailable: "
                   "get_dataset is not available yet",
        )
    return None


def _list_dataset_records():
    try:
        mod = _load_dataio_importers()
    except HTTPException:
        mod = None
    if mod is not None:
        fn = getattr(mod, "list_datasets", None)
        if callable(fn):
            try:
                return _call_adaptive(fn, primary_args=(),
                                      fallbacks=[((), {"db_path": None})])
            except TypeError:
                return fn()
    fn2 = getattr(db_module, "list_datasets", None)
    if callable(fn2):
        return fn2()
    raise HTTPException(
        status_code=503,
        detail="Dataset module 'equitylens.dataio.importers' unavailable: "
               "list_datasets is not available yet",
    )


def _evidence_categories_and_statuses():
    cats_list: Optional[list[str]] = None
    statuses_list: Optional[list[str]] = None

    def _norm(vals: Any) -> Optional[list[str]]:
        if vals is None:
            return None
        if isinstance(vals, dict):
            vals = list(vals.keys())
        if isinstance(vals, (list, tuple, set, frozenset)):
            out = []
            for v in vals:
                if isinstance(v, str):
                    out.append(v)
                elif hasattr(v, "value"):
                    out.append(str(v.value))
                else:
                    out.append(str(v))
            return out
        return None

    for mod_name in ("equitylens.evidence.categories", "equitylens.evidence.store"):
        try:
            mod = importlib.import_module(mod_name)
        except Exception:
            continue
        if cats_list is None:
            cats_list = _norm(
                getattr(mod, "REASONABLE_GROUND_CATEGORIES", None)
                or getattr(mod, "CATEGORIES", None)
                or getattr(mod, "VALID_CATEGORIES", None)
            )
        if statuses_list is None:
            statuses_list = _norm(
                getattr(mod, "STATUSES", None)
                or getattr(mod, "VALID_STATUSES", None)
                or getattr(mod, "EVIDENCE_STATUSES", None)
            )
        if cats_list is not None and statuses_list is not None:
            break
    return cats_list, statuses_list


def _evidence_store():
    mod = _load_engine("equitylens.evidence.store")
    cls = getattr(mod, "EvidenceStore", None)
    if cls is None:
        # Module-level functions fallback.
        if any(callable(getattr(mod, n, None)) for n in ("add_item", "list_items")):
            return mod
        raise HTTPException(status_code=503, detail="EvidenceStore unavailable in equitylens.evidence.store")
    try:
        return cls()
    except TypeError:
        pass
    # Adapted constructions.
    db_path = None
    try:
        db_path = str(_get_db_path())
    except Exception:
        db_path = None
    candidates = []
    if db_path:
        candidates += [
            ((), {"db_path": db_path}),
            ((), {"path": db_path}),
            ((db_path,), {}),
        ]
    last_exc = None
    for args, kwargs in candidates:
        filtered = _filter_kwargs(cls, kwargs)
        try:
            return cls(*args, **filtered)
        except TypeError as exc:
            last_exc = exc
            continue
    raise HTTPException(
        status_code=503,
        detail=f"EvidenceStore could not be constructed: {last_exc}",
    )


def _store_call(func, full_kwargs: dict, positional_candidates: list):
    """Call an EvidenceStore method tolerating signature variants.

    ``full_kwargs`` is an alias-rich superset; it is filtered to the
    callable's signature when introspectable. ValueErrors propagate.
    """
    try:
        sig = inspect.signature(func)
        params = list(sig.parameters.values())
    except (TypeError, ValueError):
        params = []
    named = [p for p in params if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY)]
    has_var_kw = any(p.kind == p.VAR_KEYWORD for p in params)
    # Single-argument dict-style methods: add_item(item_dict).
    if len(named) == 1 and not has_var_kw and named[0].name in ("item", "data", "payload", "record", "evidence"):
        try:
            return func(dict(full_kwargs))
        except (TypeError, AttributeError):
            pass
    filtered = _filter_kwargs(func, full_kwargs) if params else dict(full_kwargs)
    if filtered:
        try:
            return func(**filtered)
        except TypeError:
            pass
    # Positional fallbacks in contract order, then alias-rich kwargs.
    last_exc = None
    for args in positional_candidates:
        try:
            return func(*args)
        except TypeError as exc:
            last_exc = exc
            continue
    if filtered:
        return func(**filtered)  # re-raise the real TypeError
    raise last_exc  # type: ignore[misc]


def _evidence_item_dict(item: Any, fallback: Optional[dict] = None) -> dict:
    if isinstance(item, bool) or item is None:
        out = dict(fallback or {})
        return out
    if isinstance(item, (str, int)):
        out = dict(fallback or {})
        out.setdefault("id", item)
        return out
    d = _obj_to_dict(item)
    if not isinstance(d, dict):
        d = {"value": d}
    if fallback:
        for k, v in fallback.items():
            if k not in d and v is not None:
                d[k] = v
    id_val = d.get("id", d.get("item_id", d.get("evidence_id")))
    if id_val is not None:
        d.setdefault("id", id_val)
        d.setdefault("item_id", id_val)
    return d


# ---------------------------------------------------------------------------
# App factory
# ---------------------------------------------------------------------------

def create_app() -> FastAPI:
    app = FastAPI(title="EquityLens", version=VERSION)

    static_dir = BASE_DIR / "static"
    static_dir.mkdir(parents=True, exist_ok=True)
    (BASE_DIR / "templates").mkdir(parents=True, exist_ok=True)
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")
    templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
    # Per-app EE disclosure query budget (Agent 8): bounds repeated-query
    # differencing; process-local by design (see SECURITY.md residual risks).
    ee_query_budget = QueryBudget() if QueryBudget is not None else None

    try:
        db_module.init_db()
    except Exception:
        # DB will be (re)initialised lazily on first use; don't crash boot.
        pass

    # -- Pages ---------------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request):
        context = {"request": request, "version": VERSION}
        try:
            return templates.TemplateResponse(request, "index.html", context)
        except TypeError:
            return templates.TemplateResponse("index.html", context)

    # -- Health / methodology -------------------------------------------------

    @app.get("/api/health")
    async def health():
        return {"status": "ok", "version": VERSION}

    @app.get("/api/methodology")
    async def methodology_all():
        return METHODOLOGY

    @app.get("/api/methodology/{metric}")
    async def methodology_one(metric: str):
        if metric not in METHODOLOGY:
            raise HTTPException(status_code=404, detail=f"unknown metric '{metric}'")
        return METHODOLOGY[metric]

    # -- Synthetic datasets ----------------------------------------------------

    @app.get("/api/synthetic")
    async def synthetic_list():
        names: list[str] = []
        try:
            mod = _load_engine("equitylens.synthetic")
            test_datasets = getattr(mod, "test_datasets", None)
            if callable(test_datasets):
                try:
                    data = test_datasets()
                    if isinstance(data, dict):
                        names = [str(k) for k in data.keys()]
                except Exception:
                    names = []
            # Hospitality is always first-class.
            if "hospitality" not in names:
                hd = getattr(mod, "hospitality_demo", None)
                if callable(hd):
                    names = ["hospitality"] + names
        except HTTPException:
            names = ["hospitality"]
        # De-duplicate preserving order.
        seen = set()
        out = []
        for n in names:
            if n not in seen:
                seen.add(n)
                out.append(n)
        return out

    def _csv_cell(value: Any) -> str:
        if isinstance(value, (dict, list, tuple)):
            text = json.dumps(_jsonable(value), ensure_ascii=False)
        elif value is None:
            text = ""
        else:
            text = str(value)
        # CSV formula-injection guard (v0.2: whitespace/control-prefix aware).
        if _sanitize_cell is not None:
            return _sanitize_cell(text)
        if text[:1] in ("=", "+", "-", "@"):
            text = "'" + text
        return text

    @app.get("/api/synthetic/hospitality.csv")
    async def synthetic_hospitality_csv():
        mod = _load_engine("equitylens.synthetic")
        fn = getattr(mod, "hospitality_demo", None)
        if fn is None:
            raise HTTPException(status_code=503, detail="hospitality_demo unavailable")
        data = _obj_to_dict(fn())
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["key", "value"])
        for key, val in data.items():
            if isinstance(val, dict):
                for sub_key, sub_val in val.items():
                    writer.writerow([_csv_cell(f"{key}.{sub_key}"), _csv_cell(sub_val)])
            elif isinstance(val, list):
                for i, item in enumerate(val):
                    writer.writerow([_csv_cell(f"{key}[{i}]"), _csv_cell(item)])
            else:
                writer.writerow([_csv_cell(key), _csv_cell(val)])
        return PlainTextResponse(
            buf.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="hospitality.csv"'},
        )

    @app.get("/api/synthetic/{name}")
    async def synthetic_one(name: str):
        if name.endswith(".csv"):
            # Re-use CSV export for hospitality.csv style requests.
            base = name[: -len(".csv")]
            if base == "hospitality":
                return await synthetic_hospitality_csv()
            raise HTTPException(status_code=404, detail=f"unknown dataset '{name}'")
        mod = _load_engine("equitylens.synthetic")
        if name in ("hospitality", "hospitality_demo"):
            fn = getattr(mod, "hospitality_demo", None)
            if fn is None:
                raise HTTPException(status_code=503, detail="hospitality_demo unavailable")
            return _obj_to_dict(fn())
        test_datasets = getattr(mod, "test_datasets", None)
        if callable(test_datasets):
            data = test_datasets()
            if isinstance(data, dict) and name in data:
                return _obj_to_dict(data[name])
        raise HTTPException(status_code=404, detail=f"unknown dataset '{name}'")

    # -- Forecast / financials / feasibility -----------------------------------

    @app.post("/api/forecast")
    async def forecast(body: ForecastIn):
        _wf, _result, records, closing_by_level, closing_total, reconciled = _run_forecast(
            body.opening_by_level, body.periods
        )
        return {
            "records": records,
            "closing_by_level": closing_by_level,
            "closing_total": closing_total,
            "reconciled": reconciled,
        }

    @app.post("/api/financials")
    async def financials(body: FinancialsIn):
        payload, _fin, _res = _run_financials(
            body.opening_by_level, body.periods, body.financial_assumptions
        )
        return payload

    @app.post("/api/feasibility")
    async def feasibility(body: FeasibilityIn):
        mod = _load_engine("equitylens.core.feasibility")
        assess = getattr(mod, "assess_feasibility", None)
        if assess is None:
            raise HTTPException(status_code=503, detail="assess_feasibility unavailable")
        _wf, result, _records, _cb, _ct, _rec = _run_forecast(
            body.opening_by_level, body.periods
        )
        cls = getattr(mod, "FeasibilityConstraints", None)
        constraints_engine = None
        if cls is not None:
            c_kwargs = {
                k: v for k, v in body.constraints.model_dump().items() if v is not None
            }
            constraints_engine = _construct(
                cls,
                c_kwargs,
                positional_order=(
                    "max_recruitment_per_period",
                    "max_promotions_per_period",
                    "max_budget_per_period",
                    "min_total_headcount",
                    "max_total_headcount",
                    "training_capacity_per_period",
                ),
            )
        fin_result = None
        if body.financial_assumptions is not None:
            _payload, fin_result, _r = _run_financials(
                body.opening_by_level, body.periods, body.financial_assumptions
            )
        try:
            report = _call_adaptive(
                assess,
                primary_args=(result, constraints_engine, fin_result),
                fallbacks=[
                    ((), {"result": result, "constraints": constraints_engine,
                           "financial_result": fin_result}),
                    ((result, constraints_engine), {}),
                ],
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        report_dict = _obj_to_dict(report)
        return {
            "status": report_dict.get("status"),
            "binding_constraints": report_dict.get("binding_constraints", []),
            "explanations": report_dict.get("explanations", []),
            "checks": report_dict.get("checks", []),
            **{k: v for k, v in report_dict.items()
               if k not in ("status", "binding_constraints", "explanations", "checks")},
        }

    # -- Monte Carlo -------------------------------------------------------------

    @app.post("/api/simulate")
    async def simulate(body: SimulateIn):
        mc = _load_engine("equitylens.stats.montecarlo")
        simulate_fn = getattr(mc, "simulate_workforce", None)
        if simulate_fn is None:
            raise HTTPException(status_code=503, detail="simulate_workforce unavailable")
        workforce_mod = _load_engine("equitylens.core.workforce")
        try:
            base = _single_period_to_engine(workforce_mod, body.assumptions)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        config = None
        cfg_cls = getattr(mc, "SimulationConfig", None)
        if cfg_cls is not None:
            cfg_kwargs = {
                "n_sims": int(body.n_sims),
                "seed": int(body.seed),
                "n_periods": int(body.n_periods),
                "turnover_sd": 0.02,
                "recruitment_sd_fraction": 0.15,
            }
            if body.turnover_sd is not None:
                cfg_kwargs["turnover_sd"] = float(body.turnover_sd)
            if body.recruitment_sd_fraction is not None:
                cfg_kwargs["recruitment_sd_fraction"] = float(body.recruitment_sd_fraction)
            # v0.2 extensions (recruitment_distribution / stochastic_promotions):
            # pass through verbatim; _construct/_filter_kwargs drops them
            # if the installed SimulationConfig does not accept them.
            if getattr(body, "recruitment_distribution", None) is not None:
                cfg_kwargs["recruitment_distribution"] = body.recruitment_distribution
            if getattr(body, "stochastic_promotions", None) is not None:
                cfg_kwargs["stochastic_promotions"] = body.stochastic_promotions
            if getattr(body, "promotion_sd_fraction", None) is not None:
                cfg_kwargs["promotion_sd_fraction"] = float(body.promotion_sd_fraction)
            if getattr(body, "negbin_dispersion", None) is not None:
                cfg_kwargs["negbin_dispersion"] = float(body.negbin_dispersion)
            try:
                config = _construct(
                    cfg_cls,
                    cfg_kwargs,
                    positional_order=("n_sims", "seed", "turnover_sd", "recruitment_sd_fraction", "n_periods"),
                )
            except Exception:
                # Retry without the v0.2 pass-through keys (installed config
                # may reject their shape); only fail if the base config fails.
                base_kwargs = {
                    k: v for k, v in cfg_kwargs.items()
                    if k not in ("recruitment_distribution", "stochastic_promotions",
                                 "promotion_sd_fraction", "negbin_dispersion")
                }
                try:
                    config = _construct(
                        cfg_cls,
                        base_kwargs,
                        positional_order=("n_sims", "seed", "turnover_sd", "recruitment_sd_fraction", "n_periods"),
                    )
                except Exception as exc:
                    raise HTTPException(status_code=503, detail=f"SimulationConfig unavailable: {exc}") from exc

        opening_dict = _opening_dict(body.opening_by_level)
        try:
            if config is not None:
                result = _call_adaptive(
                    simulate_fn,
                    primary_args=(opening_dict, base, config),
                    fallbacks=[
                        ((), {"opening": opening_dict, "base": base, "config": config}),
                        ((), {"opening_by_level": opening_dict, "base_assumptions": base, "config": config}),
                    ],
                )
            else:
                result = simulate_fn(opening_dict, base)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        result_dict = _obj_to_dict(result)
        periods_raw = result_dict.get("periods") or []
        periods_out = []
        for p in periods_raw:
            if not isinstance(p, dict):
                periods_out.append(p)
                continue
            item = dict(p)
            # Alias enrichment so clients can use either naming.
            aliases = {
                "closing_total_p5": "p5",
                "closing_total_p50": "p50",
                "closing_total_p95": "p95",
                "p5": "closing_total_p5",
                "p50": "closing_total_p50",
                "p95": "closing_total_p95",
                "closing_total_mean": "mean",
                "closing_total_std": "std",
                "mean": "closing_total_mean",
                "std": "closing_total_std",
            }
            for src, dst in aliases.items():
                if src in item and dst not in item:
                    item[dst] = item[src]
            periods_out.append(item)

        deterministic_total = result_dict.get(
            "deterministic_closing_total", result_dict.get("deterministic_closing")
        )
        probability = None
        if body.target_total is not None:
            prob_fn = getattr(result, "probability_at_least", None)
            if callable(prob_fn):
                try:
                    probability = _jsonable(prob_fn(int(body.target_total)))
                except TypeError:
                    try:
                        probability = _jsonable(prob_fn(int(body.target_total), -1))
                    except Exception:
                        probability = None
                except Exception:
                    probability = None
            if probability is None and isinstance(result, dict):
                pf = result.get("probability_at_least")
                if callable(pf):
                    try:
                        probability = _jsonable(pf(int(body.target_total)))
                    except Exception:
                        probability = None

        return {
            "periods": periods_out,
            "deterministic_closing_total": deterministic_total,
            "probability_at_least_target": probability,
            "probability_at_least": probability,
            "n_sims": int(body.n_sims),
            "seed": int(body.seed),
            "n_periods": int(body.n_periods),
        }

    # -- Scenario laboratory -----------------------------------------------------

    @app.post("/api/scenarios/compare")
    async def scenarios_compare(body: CompareIn):
        scenarios_mod = _load_engine("equitylens.core.scenarios")
        names = list(body.scenario_names)
        if not names:
            raise HTTPException(status_code=422, detail="scenario_names must not be empty")
        baseline_name = "baseline" if "baseline" in names else names[0]
        workforce_mod = _load_engine("equitylens.core.workforce")
        forecast_fn = getattr(workforce_mod, "forecast_workforce", None)
        if forecast_fn is None:
            raise HTTPException(status_code=503, detail="forecast_workforce unavailable")

        per_scenario: dict[str, dict] = {}
        for name in names:
            engine_periods = _build_scenario_periods(
                scenarios_mod, name, body.opening_by_level,
                body.base_recruitment_by_level, body.n_periods,
            )
            # engine_periods are PeriodAssumptions; forecast directly.
            opening_dict = _opening_dict(body.opening_by_level)
            try:
                result = _call_adaptive(
                    forecast_fn,
                    primary_args=(opening_dict, engine_periods),
                    fallbacks=[((), {"opening": opening_dict, "periods": engine_periods})],
                )
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            records_raw = getattr(result, "records", None)
            if records_raw is None and isinstance(result, dict):
                records_raw = result.get("records", [])
            closing_series = []
            for rec in records_raw or []:
                d = _obj_to_dict(rec)
                if "closing_total" in d:
                    closing_series.append(d.get("closing_total"))
                elif isinstance(d.get("closing_by_level"), dict):
                    closing_series.append(
                        sum(_num(v) for v in d["closing_by_level"].values())
                    )
            if not closing_series:
                closing_series = [sum(_num(v) for v in opening_dict.values())]
            per_scenario[str(name)] = {
                "closing_series": closing_series,
                "final_total": closing_series[-1],
                "deviation_from_baseline_final": None,  # filled below
            }

        baseline_final = per_scenario[baseline_name]["final_total"]
        for name, data in per_scenario.items():
            data["deviation_from_baseline_final"] = _num(data["final_total"]) - _num(baseline_final)
        return {
            "baseline": baseline_name,
            "baseline_final_total": baseline_final,
            "scenarios": per_scenario,
        }

    # -- Saved scenarios (SQLite) --------------------------------------------------

    @app.post("/api/scenarios", status_code=201)
    async def scenario_save(body: ScenarioSaveIn):
        try:
            db_module.init_db()
        except Exception:
            pass
        saved = db_module.save_scenario(body.name, body.payload)
        if not saved:
            raise HTTPException(status_code=409, detail=f"scenario '{body.name}' already exists")
        _audit_security("scenario_save", {"name": body.name})
        return {"name": body.name, "created": True}

    @app.get("/api/scenarios")
    async def scenario_list():
        try:
            db_module.init_db()
        except Exception:
            pass
        return db_module.list_scenarios()

    @app.get("/api/scenarios/{name}")
    async def scenario_get(name: str):
        try:
            db_module.init_db()
        except Exception:
            pass
        row = db_module.get_scenario(name)
        if row is None:
            raise HTTPException(status_code=404, detail=f"scenario '{name}' not found")
        return row

    @app.delete("/api/scenarios/{name}", status_code=204)
    async def scenario_delete(name: str):
        try:
            db_module.init_db()
        except Exception:
            pass
        if not db_module.delete_scenario(name):
            raise HTTPException(status_code=404, detail=f"scenario '{name}' not found")
        _audit_security("scenario_delete", {"name": name})
        return JSONResponse(status_code=204, content=None)

    # -- Regulatory update centre ---------------------------------------------------

    @app.get("/api/regulatory/packages")
    async def regulatory_packages():
        try:
            reg = _load_engine("equitylens.regulatory.registry")
        except HTTPException:
            return []
        fn = getattr(reg, "list_packages", None)
        if fn is None:
            return []
        try:
            result = _call_adaptive(
                fn,
                primary_args=(REGULATORY_BASE_DIR,),
                fallbacks=[((str(REGULATORY_BASE_DIR)), {}), ((), {})],
            )
        except (FileNotFoundError, NotADirectoryError):
            return []
        return _jsonable(result)

    @app.post("/api/regulatory/{package_id}/activate")
    async def regulatory_activate(package_id: str):
        reg = _load_engine("equitylens.regulatory.registry")
        fn = getattr(reg, "activate_package", None)
        if fn is None:
            raise HTTPException(status_code=503, detail="activate_package unavailable")
        try:
            result = _call_adaptive(
                fn,
                primary_args=(package_id, REGULATORY_BASE_DIR),
                fallbacks=[
                    ((package_id, str(REGULATORY_BASE_DIR)), {}),
                    ((package_id,), {}),
                    ((), {"package_id": package_id, "base_dir": REGULATORY_BASE_DIR}),
                ],
            )
        except (ValueError, FileNotFoundError, KeyError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        try:
            db_module.init_db()
            db_module.log_regulatory_audit("activate", package_id)
            _audit_security("regulatory_activate", {"package_id": package_id})
        except Exception:
            pass
        converted = _jsonable(result)
        if isinstance(converted, dict):
            return converted
        return {"package_id": package_id, "result": converted, "activated": True}

    @app.post("/api/regulatory/rollback")
    async def regulatory_rollback():
        reg = _load_engine("equitylens.regulatory.registry")
        fn = getattr(reg, "rollback_package", None)
        if fn is None:
            raise HTTPException(status_code=503, detail="rollback_package unavailable")
        try:
            result = _call_adaptive(
                fn,
                primary_args=(REGULATORY_BASE_DIR,),
                fallbacks=[((str(REGULATORY_BASE_DIR)), {}), ((), {})],
            )
        except (ValueError, FileNotFoundError, KeyError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        try:
            db_module.init_db()
            db_module.log_regulatory_audit("rollback", None)
            _audit_security("regulatory_rollback", {})
        except Exception:
            pass
        converted = _jsonable(result)
        if isinstance(converted, dict):
            return converted
        return {"rolled_back": True, "result": converted}

    @app.get("/api/regulatory/active")
    async def regulatory_active():
        try:
            pkg = _get_active_package_raw()
        except HTTPException:
            # Registry missing -> no active package is a fair answer here.
            return {"active": None}
        if pkg is None:
            return {"active": None}
        pkg_dict = _obj_to_dict(pkg)
        if not pkg_dict:
            return {"active": None}
        # Satisfy both {"active": {...}} and flat summary expectations.
        merged = {"active": pkg_dict}
        for k, v in pkg_dict.items():
            if k not in merged:
                merged[k] = v
        return merged

    # -- Employment Equity aggregate analysis -----------------------------------------

    @app.post("/api/ee/analysis")
    async def ee_analysis(body: EEAnalysisIn, request: Request):
        # Disclosure query budget: bounds repeated-query differencing (429).
        if ee_query_budget is not None and DisclosureBudgetExceeded is not None:
            _host = (request.client.host if request.client else None) or "local"
            try:
                ee_query_budget.check_and_record(str(_host))
            except DisclosureBudgetExceeded as exc:
                raise HTTPException(status_code=429, detail=str(exc)) from exc
        threshold = int(body.small_group_threshold)
        representation = body.representation or {}

        # Active package / targets (best-effort: missing registry = insufficient info).
        targets: dict[str, dict[str, float]] = {}
        ready = False
        reason = "no active regulatory package"
        sector_mismatch = False
        try:
            pkg = _get_active_package_raw()
        except Exception:
            pkg = None
        if pkg is not None:
            targets, ready, reason, sector_mismatch = _extract_targets(pkg, body.sector)

        levels_out: dict[str, Any] = {}
        suppressed_total = 0
        any_target_match = False

        for level, groups in representation.items():
            groups = groups or {}
            # v0.2 security fix: shares use a VISIBLE-ONLY denominator
            # (labelled below). Including suppressed counts in the
            # denominator would let suppressed totals be derived by
            # subtraction (differencing leak).
            visible_total = sum(
                int(_num(c)) for c in groups.values() if int(_num(c)) >= threshold
            )
            disclosed: dict[str, Any] = {}
            suppressed_here = 0
            for group, count in groups.items():
                c_int = int(_num(count))
                if c_int < threshold:
                    suppressed_here += 1
                    continue  # never emit name, count or share for suppressed groups
                share = (c_int / visible_total) if visible_total > 0 else 0.0
                entry: dict[str, Any] = {
                    "count": c_int,
                    "representation_share": share,
                }
                target_percent = None
                if ready:
                    # Exact level/group match first, then case-insensitive.
                    lvl_targets = targets.get(str(level))
                    if lvl_targets is None:
                        for tk, tv in targets.items():
                            if _norm_text(tk) == _norm_text(level):
                                lvl_targets = tv
                                break
                    if isinstance(lvl_targets, dict):
                        if group in lvl_targets:
                            target_percent = lvl_targets[group]
                        else:
                            for gk, gv in lvl_targets.items():
                                if _norm_text(gk) == _norm_text(group):
                                    target_percent = gv
                                    break
                if target_percent is not None:
                    any_target_match = True
                    tp = _num(target_percent)
                    entry["target_percent"] = tp
                    entry["target_share"] = tp / 100.0
                    entry["representation_gap"] = share - (tp / 100.0)
                disclosed[str(group)] = entry
            suppressed_total += suppressed_here
            levels_out[str(level)] = {
                "groups": disclosed,
                "suppressed_count": suppressed_here,
                "share_denominator": (
                    "visible_groups_only_excluding_suppressed"
                    if suppressed_here
                    else "all_groups"
                ),
                "denominator_note": (
                    "Shares exclude suppressed groups from the denominator "
                    "so suppressed counts cannot be derived by subtraction."
                    if suppressed_here
                    else "No groups suppressed at this level."
                ),
            }

        if ready and any_target_match:
            status = "computed"
            reason_out = None
        elif ready and not any_target_match:
            status = "insufficient_information"
            reason_out = (
                "active package has no target matching the requested sector/levels/groups"
            )
        else:
            status = "insufficient_information"
            reason_out = reason or "insufficient information to compute representation gaps"

        return {
            "sector": body.sector,
            "status": status,
            "reason": reason_out,
            "small_group_threshold": threshold,
            "suppressed_count": suppressed_total,
            "suppressed_groups_count": suppressed_total,
            "levels": levels_out,
            "representation": {
                lvl: {g: e["representation_share"] for g, e in data["groups"].items()}
                for lvl, data in levels_out.items()
            },
            "disclaimer": EE_DISCLAIMER,
        }

    # -- v0.2 Data import / datasets ------------------------------------------

    @app.get("/api/data/templates/{name}")
    async def data_template(name: str):
        clean = str(name or "").strip().lower()
        if clean.endswith(".csv"):
            clean = clean[: -len(".csv")]
        if clean not in ("workforce", "movements"):
            raise HTTPException(status_code=404, detail=f"unknown template '{name}'")
        mod = _load_dataio_templates()
        fn_names = (
            [f"{clean}_template_csv", f"get_{clean}_template", f"{clean}_csv", "template_csv"]
            if clean == "workforce"
            else [f"{clean}_template_csv", f"get_{clean}_template", f"{clean}_csv", "template_csv"]
        )
        fn = None
        for candidate in fn_names:
            c = getattr(mod, candidate, None)
            if callable(c):
                fn = c
                break
        if fn is None:
            raise HTTPException(
                status_code=503,
                detail=f"Template function for '{clean}' unavailable in equitylens.dataio.templates",
            )
        try:
            content = _call_adaptive(
                fn,
                primary_args=(),
                primary_kwargs={},
                fallbacks=[((clean,), {}), ((), {"kind": clean}), ((), {"name": clean})],
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if isinstance(content, bytes):
            text = content.decode("utf-8", errors="replace")
        else:
            text = str(content)
        return PlainTextResponse(
            text,
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{clean}.csv"'},
        )

    @app.post("/api/data/preview")
    async def data_preview(body: DataPreviewIn):
        mod = _load_dataio_importers()
        fn = getattr(mod, "preview_import", None)
        if fn is None:
            raise HTTPException(status_code=503, detail="preview_import unavailable in equitylens.dataio.importers")
        kind = _normalize_data_kind(body.kind)
        full = {"csv_text": body.csv_text, "kind": kind, "text": body.csv_text,
                "data": body.csv_text, "content": body.csv_text}
        try:
            result = _call_adaptive(
                fn,
                primary_args=(body.csv_text, kind),
                fallbacks=[
                    ((), _filter_kwargs(fn, full)),
                    ((body.csv_text,), {}),
                ],
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        out = _report_to_dict(result)
        out.setdefault("issues", [])
        out.setdefault("duplicates", [])
        out.setdefault("committed", False)
        if "payload" not in out:
            out.setdefault("payload", None)
        return out

    @app.post("/api/data/import")
    async def data_import(body: DataImportIn):
        mod = _load_dataio_importers()
        fn = getattr(mod, "import_dataset", None)
        if fn is None:
            raise HTTPException(status_code=503, detail="import_dataset unavailable in equitylens.dataio.importers")
        kind = _normalize_data_kind(body.kind)
        full = {"csv_text": body.csv_text, "name": body.name, "kind": kind,
                "commit": bool(body.commit), "text": body.csv_text,
                "dataset_name": body.name}
        try:
            result = _call_adaptive(
                fn,
                primary_args=(body.csv_text, body.name, kind),
                primary_kwargs={"commit": bool(body.commit)},
                fallbacks=[
                    ((body.csv_text, body.name, kind), {}),
                    ((), _filter_kwargs(fn, full)),
                    ((body.csv_text, body.name, kind), {"commit": bool(body.commit)}),
                ],
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except Exception as exc:
            msg = str(exc).lower()
            if "duplicate" in msg or "already exist" in msg or "already exists" in msg or "integrity" in msg:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            # sqlite IntegrityError class name check without importing a specific backend.
            if exc.__class__.__name__ in ("IntegrityError", "UniqueViolation"):
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            raise HTTPException(status_code=503, detail=f"import_dataset failed: {exc}") from exc
        out = _report_to_dict(result)
        out.setdefault("issues", [])
        out.setdefault("duplicates", [])
        out.setdefault("committed", bool(body.commit))
        out.setdefault("name", body.name)
        out.setdefault("dataset_name", body.name)
        out.setdefault("kind", kind)
        return out

    @app.get("/api/data/datasets")
    async def data_datasets_list():
        result = _list_dataset_records()
        converted = _jsonable(result)
        if isinstance(converted, dict):
            for key in ("datasets", "items", "data", "results"):
                if isinstance(converted.get(key), list):
                    return converted[key]
        return converted

    @app.get("/api/data/datasets/{name}")
    async def data_dataset_get(name: str):
        record = _get_dataset_record(name)
        if record is None:
            raise HTTPException(status_code=404, detail=f"dataset '{name}' not found")
        return _dataset_record_to_dict(record, name)

    @app.post("/api/data/compare")
    async def data_compare(body: DataCompareIn):
        name_a = body.name_a or body.dataset_a
        name_b = body.name_b or body.dataset_b
        if body.a is not None:
            payload_a = body.a
        elif name_a:
            rec_a = _get_dataset_record(name_a)
            if rec_a is None:
                raise HTTPException(status_code=404, detail=f"dataset '{name_a}' not found")
            payload_a = _extract_dataset_payload(rec_a)
        else:
            raise HTTPException(status_code=422, detail="provide a (payload) or name_a")
        if body.b is not None:
            payload_b = body.b
        elif name_b:
            rec_b = _get_dataset_record(name_b)
            if rec_b is None:
                raise HTTPException(status_code=404, detail=f"dataset '{name_b}' not found")
            payload_b = _extract_dataset_payload(rec_b)
        else:
            raise HTTPException(status_code=422, detail="provide b (payload) or name_b")
        mod = _load_dataio_importers()
        fn = getattr(mod, "compare_datasets", None)
        if fn is None:
            raise HTTPException(status_code=503, detail="compare_datasets unavailable in equitylens.dataio.importers")
        full = {"a": payload_a, "b": payload_b, "payload_a": payload_a, "payload_b": payload_b,
                "dataset_a": payload_a, "dataset_b": payload_b,
                "left": payload_a, "right": payload_b}
        try:
            result = _call_adaptive(
                fn,
                primary_args=(payload_a, payload_b),
                fallbacks=[((), _filter_kwargs(fn, full))],
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        converted = _jsonable(result)
        if isinstance(converted, dict):
            return converted
        return {"comparison": converted}

    # -- v0.2 DB status / backup / restore -------------------------------------

    @app.get("/api/db/status")
    async def db_status():
        fn = getattr(db_module, "database_status", None)
        if callable(fn):
            try:
                result = _call_adaptive(
                    fn,
                    primary_args=(),
                    fallbacks=[((), {"db_path": str(_get_db_path())}),
                               ((str(_get_db_path()),), {})],
                )
                return _enrich_db_status(_report_to_dict(result))
            except HTTPException:
                raise
            except Exception:
                return _local_db_status()
        return _local_db_status()

    @app.post("/api/backup")
    async def backup_create(body: Optional[BackupIn] = Body(default=None)):
        # body may be absent when the client posts without a JSON payload.
        raw_name = body.filename if body is not None else None
        if raw_name:
            filename = _validate_backup_filename(raw_name)
        else:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
            filename = f"equitylens-{stamp}-{uuid.uuid4().hex[:6]}.db"
        backup_dir = _backup_dir_path()
        backup_dir.mkdir(parents=True, exist_ok=True)
        dest = backup_dir / filename
        mod = _load_backup_module()
        fn = getattr(mod, "backup_database", None) if mod is not None else None
        backup_result: Any = None
        if callable(fn):
            db_path_str = str(_get_db_path())
            try:
                backup_result = _call_adaptive(
                    fn,
                    primary_args=(str(dest),),
                    fallbacks=[
                        ((dest,), {}),
                        ((), {"dest": str(dest), "db_path": db_path_str}),
                        ((), {"destination": str(dest), "db_path": db_path_str}),
                        ((str(dest), db_path_str), {}),
                    ],
                )
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            except HTTPException:
                raise
            except Exception as exc:
                raise HTTPException(status_code=503, detail=f"backup_database failed: {exc}") from exc
        else:
            # Agent 3's backup module has not landed yet: local fallback.
            backup_result = _backup_create_local(dest, _get_db_path())
        verify = _verify_backup(dest) if dest.exists() else {
            "verified": False, "valid": False, "ok": False,
            "error": "backup file was not created",
        }
        base = _report_to_dict(backup_result) if backup_result is not None else {}
        out: dict[str, Any] = {}
        out.update(base)
        out.update(verify)
        out.setdefault("filename", filename)
        out["filename"] = filename
        out.setdefault("path", str(dest))
        out["path"] = str(dest)
        out.setdefault("backup_path", str(dest))
        if "size_bytes" not in out and dest.exists():
            out["size_bytes"] = dest.stat().st_size
        return out

    @app.get("/api/backups")
    async def backups_list():
        backup_dir = _backup_dir_path()
        if not backup_dir.exists():
            return []
        entries = []
        for path in sorted(backup_dir.iterdir(), key=lambda p: p.name):
            if not path.is_file():
                continue
            verify = _verify_backup(path)
            entry: dict[str, Any] = {
                "filename": path.name,
                "path": str(path),
                "backup_path": str(path),
                "size_bytes": path.stat().st_size,
                "modified_at": datetime.fromtimestamp(
                    path.stat().st_mtime, tz=timezone.utc
                ).isoformat(),
            }
            entry.update({k: v for k, v in verify.items() if k not in entry})
            entries.append(entry)
        return entries

    @app.post("/api/restore")
    async def restore_create(body: RestoreIn):
        filename = _validate_backup_filename(body.filename)
        backup_dir = _backup_dir_path()
        if _join_within_base is not None:
            try:
                src = _join_within_base(backup_dir, filename)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        else:
            src = backup_dir / filename
        if not src.exists() or not src.is_file():
            raise HTTPException(status_code=422, detail=f"backup '{filename}' not found")
        verify = _verify_backup(src)
        if verify.get("verified") is False or verify.get("valid") is False:
            # Only block on an explicit negative verdict.
            if verify.get("verified") is False and verify.get("valid") in (False, None):
                raise HTTPException(status_code=422, detail=f"backup '{filename}' failed verification")
            if verify.get("valid") is False and "verified" not in verify:
                raise HTTPException(status_code=422, detail=f"backup '{filename}' failed verification")
        dest_db = _get_db_path()
        mod = _load_backup_module()
        fn = getattr(mod, "restore_database", None) if mod is not None else None
        result: Any = None
        if callable(fn):
            db_path_str = str(dest_db)
            try:
                result = _call_adaptive(
                    fn,
                    primary_args=(str(src),),
                    fallbacks=[
                        ((src,), {}),
                        ((str(src), db_path_str), {}),
                        ((), {"src": str(src), "db_path": db_path_str}),
                        ((), {"source": str(src), "db_path": db_path_str}),
                        ((), {"backup_path": str(src), "dest": db_path_str}),
                    ],
                )
            except HTTPException:
                raise
            except (FileNotFoundError, ValueError) as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            except Exception as exc:
                msg = str(exc).lower()
                if "not found" in msg or "invalid" in msg or "corrupt" in msg or "verif" in msg:
                    raise HTTPException(status_code=422, detail=str(exc)) from exc
                raise HTTPException(status_code=409, detail=f"restore failed: {exc}") from exc
        else:
            try:
                result = _restore_local(src, dest_db)
            except Exception as exc:
                raise HTTPException(status_code=422, detail=f"restore failed: {exc}") from exc
        base = _report_to_dict(result) if result is not None else {}
        out: dict[str, Any] = {"restored": True, "filename": filename, "path": str(src)}
        out.update({k: v for k, v in base.items() if k not in out})
        out.update({k: v for k, v in verify.items() if k not in out})
        out.setdefault("restored", True)
        return out

    # -- v0.2 Succession planning ------------------------------------------------

    @app.post("/api/succession")
    async def succession_assess(body: SuccessionIn):
        mod = _load_engine("equitylens.succession.planner")
        assess = getattr(mod, "assess_succession", None)
        if assess is None:
            raise HTTPException(status_code=503, detail="assess_succession unavailable in equitylens.succession.planner")
        _wf, result, _records, _cb, _ct, _rec = _run_forecast(
            body.opening_by_level, body.periods
        )
        fin_result = None
        if body.financial_assumptions is not None:
            if isinstance(body.financial_assumptions, dict):
                allowed = set(FinancialAssumptionsIn.model_fields.keys())
                fa_model = FinancialAssumptionsIn(
                    **{k: v for k, v in body.financial_assumptions.items() if k in allowed}
                )
            else:
                fa_model = body.financial_assumptions
            _payload, fin_result, _r = _run_financials(
                body.opening_by_level, body.periods, fa_model
            )
        config_dict = dict(body.config or {})
        # Tolerate a comma-separated leadership_levels string from the UI.
        if isinstance(config_dict.get("leadership_levels"), str):
            config_dict["leadership_levels"] = [
                s.strip() for s in config_dict["leadership_levels"].split(",") if s.strip()
            ]
        config_obj: Any = config_dict
        cfg_cls = getattr(mod, "SuccessionConfig", None)
        if cfg_cls is not None:
            try:
                config_obj = _construct(cfg_cls, dict(config_dict))
            except TypeError:
                # Fill only signature-required fields the caller omitted.
                filled = dict(config_dict)
                try:
                    sig = inspect.signature(cfg_cls)
                    for pname, param in sig.parameters.items():
                        if param.default is inspect.Parameter.empty and pname not in filled:
                            if pname == "leadership_levels":
                                filled[pname] = list((body.opening_by_level or {}).keys())
                            elif pname in ("promotion_readiness_rate", "training_cost_per_promotion"):
                                filled[pname] = 0.0
                            elif isinstance(param.annotation, str) and "list" in param.annotation:
                                filled[pname] = []
                            else:
                                filled[pname] = 0.0
                except (TypeError, ValueError):
                    pass
                config_obj = _construct(cfg_cls, filled)
        try:
            report = _call_adaptive(
                assess,
                primary_args=(result, config_obj, fin_result),
                fallbacks=[
                    ((result, config_obj), {}),
                    ((), {"result": result, "config": config_obj,
                          "financial_result": fin_result}),
                    ((), {"forecast_result": result, "config": config_obj,
                          "financial_result": fin_result}),
                ],
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        summary_fn = getattr(mod, "succession_summary", None)
        summary: Any = None
        if callable(summary_fn):
            try:
                summary = _call_adaptive(summary_fn, primary_args=(report,), fallbacks=[])
            except TypeError:
                summary = None
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        if summary is None:
            summary = report
        if isinstance(summary, dict):
            out = _jsonable(summary)
        else:
            converted = _jsonable(summary)
            out = converted if isinstance(converted, dict) else {"summary": converted}
        report_dict = _report_to_dict(report)
        # Normalise aliases so clients always find levels + warnings.
        if "levels" not in out:
            for key in ("by_level", "level_assessments", "leadership_levels",
                        "levels_assessment", "level_summaries"):
                if key in out:
                    out["levels"] = out[key]
                    break
                if key in report_dict:
                    out["levels"] = report_dict[key]
                    break
        if "levels" not in out:
            out["levels"] = {}
        if "warnings" not in out:
            for key in ("warnings", "warning_messages", "gaps", "issues"):
                if key in report_dict:
                    out["warnings"] = report_dict[key]
                    break
        out.setdefault("warnings", [])
        return out

    # -- v0.2 Evidence register ---------------------------------------------------

    @app.get("/api/evidence/completeness")
    async def evidence_completeness():
        store = _evidence_store()
        fn = getattr(store, "completeness", None)
        if not callable(fn):
            raise HTTPException(status_code=503, detail="EvidenceStore.completeness unavailable")
        try:
            result = _call_adaptive(fn, primary_args=(), fallbacks=[])
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        converted = _jsonable(result)
        return converted if isinstance(converted, dict) else {"completeness": converted}

    @app.get("/api/evidence/report")
    async def evidence_report():
        store = _evidence_store()
        fn = getattr(store, "export_report", None)
        if not callable(fn):
            raise HTTPException(status_code=503, detail="EvidenceStore.export_report unavailable")
        try:
            result = _call_adaptive(fn, primary_args=(), fallbacks=[])
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if isinstance(result, str):
            return {"report": result, "text": result,
                    "disclaimer": EVIDENCE_REPORT_DISCLAIMER}
        out = _report_to_dict(result)
        out.setdefault("disclaimer", EVIDENCE_REPORT_DISCLAIMER)
        return out

    @app.post("/api/evidence/expire-overdue")
    async def evidence_expire(body: Optional[EvidenceExpireIn] = Body(default=None)):
        store = _evidence_store()
        fn = getattr(store, "expire_overdue", None)
        if not callable(fn):
            raise HTTPException(status_code=503, detail="EvidenceStore.expire_overdue unavailable")
        today = body.today if body is not None else None
        full: dict[str, Any] = {}
        if today:
            full["today"] = today
        candidates = [(today,)] if today else [()]
        try:
            result = _store_call(fn, full, candidates)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if isinstance(result, bool):
            n = 1 if result else 0
            return {"expired": n}
        if isinstance(result, int):
            return {"expired": int(result)}
        if isinstance(result, dict):
            out = _jsonable(result)
            n = None
            for key in ("expired", "expired_count", "count", "n", "updated"):
                if key in out:
                    n = out[key]
                    break
            if n is None:
                n = 0
                for v in out.values():
                    if isinstance(v, list):
                        n = len(v)
                        break
            out["expired"] = int(_num(n))
            return out
        if isinstance(result, (list, tuple)):
            return {"expired": len(result)}
        return {"expired": int(_num(result))}

    @app.get("/api/evidence")
    async def evidence_list(status: Optional[str] = None, category: Optional[str] = None):
        store = _evidence_store()
        fn = getattr(store, "list_items", None)
        if not callable(fn):
            raise HTTPException(status_code=503, detail="EvidenceStore.list_items unavailable")
        full = {"status": status, "category": category}
        try:
            result = _store_call(fn, full, [(), (status, category)])
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        converted = _jsonable(result)
        if isinstance(converted, dict):
            for key in ("items", "evidence", "results", "data"):
                if isinstance(converted.get(key), list):
                    return [_evidence_item_dict(i) for i in converted[key]]
            return converted
        if isinstance(converted, list):
            return [_evidence_item_dict(i) for i in converted]
        return []

    @app.post("/api/evidence")
    async def evidence_create(body: EvidenceCreateIn):
        store = _evidence_store()
        categories, _statuses = _evidence_categories_and_statuses()
        if categories and body.category not in categories:
            raise HTTPException(
                status_code=422,
                detail=f"invalid category '{body.category}': must be one of {categories}",
            )
        fn = getattr(store, "add_item", None)
        if not callable(fn):
            raise HTTPException(status_code=503, detail="EvidenceStore.add_item unavailable")
        full = {
            "title": body.title,
            "category": body.category,
            "description": body.description,
            "source_ref": body.source_ref,
            "scenario_name": body.scenario_name,
            "review_due": body.review_due,
            "author_role": body.author_role,
            "source": body.source_ref,
            "scenario": body.scenario_name,
            "due_date": body.review_due,
            "review_due_date": body.review_due,
        }
        positional = [
            (body.title, body.category, body.description, body.source_ref,
             body.scenario_name, body.review_due),
            (body.title, body.category, body.description),
        ]
        # The landed store takes an EvidenceItem dataclass, not a dict.
        result = None
        item_obj = None
        try:
            ev_mod = importlib.import_module("equitylens.evidence.store")
            item_cls = getattr(ev_mod, "EvidenceItem", None)
            if item_cls is not None:
                item_obj = _construct(
                    item_cls,
                    {
                        "title": body.title,
                        "category": body.category,
                        "description": body.description or "",
                        "source_ref": body.source_ref or "",
                        "scenario_name": body.scenario_name,
                        "review_due": body.review_due,
                    },
                )
        except Exception:
            item_obj = None
        if item_obj is not None:
            try:
                result = fn(item_obj)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            except (TypeError, AttributeError):
                result = None
        if result is None and item_obj is None:
            try:
                result = _store_call(fn, full, positional)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        elif result is None:
            # EvidenceItem construction existed but the call fell through:
            # retry via the generic adaptive path before giving up.
            try:
                result = _store_call(fn, full, positional)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        fallback = {k: v for k, v in full.items()
                    if k in ("title", "category", "description", "source_ref",
                             "scenario_name", "review_due") }
        return _evidence_item_dict(result, fallback)

    @app.post("/api/evidence/{item_id}/status")
    async def evidence_status(item_id: str, body: EvidenceStatusIn):
        store = _evidence_store()
        _cats, statuses = _evidence_categories_and_statuses()
        if statuses and body.status not in statuses:
            raise HTTPException(
                status_code=422,
                detail=f"invalid status '{body.status}': must be one of {statuses}",
            )
        fn = getattr(store, "update_status", None)
        if not callable(fn):
            raise HTTPException(status_code=503, detail="EvidenceStore.update_status unavailable")
        full = {
            "id": item_id, "item_id": item_id, "evidence_id": item_id,
            "status": body.status, "new_status": body.status,
            "target_status": body.status,
            "author_role": body.author_role, "actor_role": body.author_role,
            "updated_by": body.author_role,
        }
        positional = [
            (item_id, body.status, body.author_role),
            (item_id, body.status),
        ]
        try:
            result = _store_call(fn, full, positional)
        except (KeyError, LookupError, FileNotFoundError) as exc:
            raise HTTPException(status_code=404, detail=f"evidence item '{item_id}' not found") from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return _evidence_item_dict(result, {"id": item_id, "item_id": item_id, "status": body.status})

    @app.post("/api/evidence/{item_id}/notes")
    async def evidence_note(item_id: str, body: EvidenceNoteIn):
        note_text = body.note or body.text or body.content or ""
        if not note_text.strip():
            raise HTTPException(status_code=422, detail="note text is required")
        store = _evidence_store()
        fn = getattr(store, "add_note", None)
        if not callable(fn):
            raise HTTPException(status_code=503, detail="EvidenceStore.add_note unavailable")
        full = {
            "id": item_id, "item_id": item_id, "evidence_id": item_id,
            "note": note_text, "text": note_text, "content": note_text, "body": note_text,
            "author_role": body.author_role, "actor_role": body.author_role,
            "author": body.author_role,
        }
        positional = [
            (item_id, note_text, body.author_role),
            (item_id, note_text),
        ]
        try:
            result = _store_call(fn, full, positional)
        except (KeyError, LookupError, FileNotFoundError) as exc:
            raise HTTPException(status_code=404, detail=f"evidence item '{item_id}' not found") from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return _evidence_item_dict(
            result, {"id": item_id, "item_id": item_id, "note": note_text}
        )

    app.state.templates = templates
    return app


app = create_app()


def run() -> None:
    """Entry point for the `equitylens` console script (pyproject)."""
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)


if __name__ == "__main__":
    run()
