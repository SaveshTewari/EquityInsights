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
import html as _html
import io
import importlib
import inspect
import json
import math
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
from equitylens.security.disclosure import MIN_GROUP_SIZE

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
    from equitylens.security.disclosure import (
        DisclosureBudgetExceeded,
        PersistentQueryBudget,
        QueryBudget,
    )
except Exception:  # pragma: no cover
    DisclosureBudgetExceeded = None  # type: ignore[assignment,misc]
    PersistentQueryBudget = None  # type: ignore[assignment,misc]
    QueryBudget = None  # type: ignore[assignment,misc]
try:
    from equitylens.security.auth import AuthStore, LoginRateLimiter
    from equitylens.security.http_guard import (
        apply_security_headers,
        csrf_allows,
        is_allowed_host,
    )
except Exception:  # pragma: no cover
    AuthStore = None  # type: ignore[assignment,misc]
    LoginRateLimiter = None  # type: ignore[assignment,misc]
    apply_security_headers = None  # type: ignore[assignment,misc]
    csrf_allows = None  # type: ignore[assignment,misc]
    is_allowed_host = None  # type: ignore[assignment,misc]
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
VERSION = "0.3.0"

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


class LoginIn(BaseModel):
    username: str = Field(min_length=1)
    password: str = Field(min_length=1)


class SimulateIn(BaseModel):
    opening_by_level: dict[str, CountInt] = Field(default_factory=dict)
    assumptions: PeriodIn = Field(default_factory=PeriodIn)
    n_sims: int = Field(default=500, ge=1, le=10000)
    seed: int = 42
    n_periods: int = Field(default=12, ge=1, le=120)
    target_total: Optional[Annotated[int, Field(strict=True, ge=0)]] = None
    turnover_sd: Optional[float] = Field(default=None, ge=0.0)
    recruitment_sd_fraction: Optional[float] = Field(default=None, ge=0.0)
    # v0.2 teammate SimulationConfig extensions: passed through when
    # present in the request; dropped by _filter_kwargs if the installed
    # config class does not (yet) accept them.
    recruitment_distribution: Optional[Any] = None
    stochastic_promotions: Optional[Any] = None
    promotion_sd_fraction: Optional[float] = Field(default=None, ge=0.0)
    negbin_dispersion: Optional[float] = Field(default=None, ge=0.0)
    # v0.3 correlated-shock pass-through: nested under "shock"; converted
    # to equitylens.stats.shocks.ShockConfig when that module has landed
    # and SimulationConfig accepts a "shock" field; otherwise inspected
    # defensively and ignored safely (never breaks a plain simulation).
    shock: Optional[Any] = None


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
    small_group_threshold: int = Field(default=MIN_GROUP_SIZE, strict=True, ge=MIN_GROUP_SIZE, le=100000)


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


# --- v0.3: stress testing -----------------------------------------------------

class StressIn(BaseModel):
    opening_by_level: dict[str, CountInt] = Field(default_factory=dict)
    # Alias accepted for robustness (opening_by_level takes precedence).
    opening: Optional[dict[str, CountInt]] = None
    periods: list[PeriodIn] = Field(default_factory=list)
    financial_assumptions: Optional[FinancialAssumptionsIn] = None
    stress: Optional[dict[str, Any]] = None
    preset: Optional[str] = None


# --- v0.3: backtesting / calibration -------------------------------------------

class BacktestIn(BaseModel):
    history: list[float] = Field(default_factory=list)
    min_train: int = Field(default=3, ge=1, le=100000)
    horizon: int = Field(default=1, ge=1, le=120)


class TurnoverParamsIn(BaseModel):
    records: list[dict[str, Any]] = Field(default_factory=list)


# --- v0.3: interoperability ------------------------------------------------------

class InteropValidateIn(BaseModel):
    payload: Any = None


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
        "denominator": "Full level for workforce_share. When any group is suppressed, workforce_share is withheld and representation_share describes visible groups only.",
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
        "denominator": "Full level headcount. Gaps are withheld for levels with suppression.",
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
        if isinstance(percent, bool) or not isinstance(percent, (int, float)) or not 0 <= percent <= 100:
            return
        targets.setdefault(str(level), {})[str(group)] = percent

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
                            register(lvl, grp, tp)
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
                if t_sector and _norm_text(t_sector) != _norm_text(sector):
                    found_sector_mismatch = True
                    return
                if node.get("verification_status", "verified") == "verified":
                    register(level, group, tp)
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
# v0.3 helpers: stress / calibration / interop / reports (teammate modules)
# All teammate imports are lazy/defensive. When a module has not landed
# yet its JSON endpoints return clear 503s (via _load_engine);
# when it has landed, calls are adapted to several plausible signatures
# so minor contract drift does not break the API. Small local shaping
# fallbacks (naive backtest metrics, pooled turnover, closing-arithmetic
# checks, report-page fallback HTML) only run to *shape/enrich* results
# from a present module or to render the print page when the report
# builder is absent — they never invent statutory/engine values.
# ---------------------------------------------------------------------------

REPORT_KINDS = (
    "workforce", "scenario", "ee", "succession",
    "evidence", "stress", "quality", "full",
)
REPORT_KIND_SET = frozenset(REPORT_KINDS)
REPORT_DISCLAIMER = (
    "Descriptive planning information only. This report does not determine "
    "legal compliance and must not be used for individual selection, "
    "ranking, dismissal or proxy inference."
)


def _load_optional_module(module_name: str):
    try:
        return importlib.import_module(module_name)
    except Exception:
        return None


def _preset_to_dict(raw: Any) -> dict:
    if raw is None:
        return {}
    if isinstance(raw, dict):
        return _jsonable(raw)
    converted = _jsonable(raw)
    return converted if isinstance(converted, dict) else {"value": converted}


def _presets_listing(mod) -> tuple[list[str], dict]:
    """Return (preset names, {name: assumptions-dict}) from STRESS_PRESETS."""
    raw = getattr(mod, "STRESS_PRESETS", None)
    if raw is None:
        raw = getattr(mod, "PRESETS", None)
    details: dict[str, dict] = {}
    if isinstance(raw, dict):
        for key, val in raw.items():
            details[str(key)] = _preset_to_dict(val)
    elif isinstance(raw, (list, tuple, set, frozenset)):
        for idx, item in enumerate(raw):
            if isinstance(item, str):
                details[item] = {}
            elif isinstance(item, dict):
                name = str(item.get("name") or item.get("preset") or item.get("id") or f"preset-{idx}")
                details[name] = _jsonable(item)
            else:
                d = _preset_to_dict(item)
                name = str(d.get("name") or getattr(item, "name", None) or f"preset-{idx}")
                details[name] = d
    elif raw is not None:
        converted = _jsonable(raw)
        if isinstance(converted, dict):
            for key, val in converted.items():
                details[str(key)] = _preset_to_dict(val)
    return list(details.keys()), details


def _find_preset(details: dict, name: str):
    """Case-insensitive preset lookup. Returns (found, assumptions-dict)."""
    if name in details:
        return True, dict(details[name] or {})
    wanted = str(name or "").strip().lower()
    for key, val in details.items():
        if str(key).strip().lower() == wanted:
            return True, dict(val or {})
    return False, {}


def _series_from_value(v: Any) -> list[float]:
    if v is None or isinstance(v, bool):
        return []
    if isinstance(v, (int, float)):
        return [float(v)]
    if isinstance(v, dict):
        for key in ("closing_series", "closing_totals", "totals", "series",
                    "values", "closing", "periods", "records"):
            if key in v:
                out = _series_from_value(v[key])
                if out:
                    return out
        return []
    if isinstance(v, (list, tuple)):
        if v and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v):
            return [float(x) for x in v]
        out: list[float] = []
        for item in v:
            if isinstance(item, (int, float)) and not isinstance(item, bool):
                out.append(float(item))
            elif isinstance(item, dict):
                for key in ("closing_total", "closing", "total", "value", "headcount"):
                    if isinstance(item.get(key), (int, float)):
                        out.append(float(item[key]))
                        break
        return out
    converted = _jsonable(v)
    if converted is not v and isinstance(converted, (list, dict)):
        return _series_from_value(converted)
    return []


def _extract_baseline_stressed_series(out: Any) -> tuple[list[float], list[float]]:
    baseline: list[float] = []
    stressed: list[float] = []
    if not isinstance(out, dict):
        return baseline, stressed
    for key in ("baseline_series", "baseline_closing_series", "baseline_totals",
                "baseline", "base_series", "base_totals"):
        if key in out:
            baseline = _series_from_value(out[key])
            if baseline:
                break
    for key in ("stressed_series", "stressed_closing_series", "stressed_totals",
                "stressed", "stress_series", "stress_totals", "stress_scenario",
                "scenario_stressed"):
        if key in out:
            stressed = _series_from_value(out[key])
            if stressed:
                break
    if not (baseline and stressed):
        periods = out.get("periods") or out.get("records") or out.get("results")
        if isinstance(periods, list):
            b_series: list[float] = []
            s_series: list[float] = []
            for item in periods:
                if not isinstance(item, dict):
                    continue
                # Exact keys first (v0.3 QA defect fix): substring matching
                # let stressed_total (a cost) overwrite stressed_closing.
                b_val = item.get("baseline_closing")
                s_val = item.get("stressed_closing")
                if not isinstance(b_val, (int, float)) or isinstance(b_val, bool):
                    b_val = None
                if not isinstance(s_val, (int, float)) or isinstance(s_val, bool):
                    s_val = None
                if b_val is None or s_val is None:
                    for key, val in item.items():
                        lk = str(key).lower()
                        if isinstance(val, (int, float)) and not isinstance(val, bool):
                            if "cost" in lk or "shortfall" in lk or "total" in lk:
                                continue
                            if b_val is None and ("baseline" in lk or lk in ("base",)):
                                b_val = float(val)
                            elif s_val is None and ("stressed" in lk or "stress" in lk):
                                s_val = float(val)
                if b_val is not None:
                    b_val = float(b_val)
                if s_val is not None:
                    s_val = float(s_val)
                if b_val is not None:
                    b_series.append(b_val)
                if s_val is not None:
                    s_series.append(s_val)
            if not baseline and b_series:
                baseline = b_series
            if not stressed and s_series:
                stressed = s_series
    return baseline, stressed


def _find_number_by_key_fragments(obj: Any, fragments: tuple[str, ...]) -> Any:
    """First numeric value whose key contains all fragments (BFS-ish)."""
    if isinstance(obj, dict):
        for key, val in obj.items():
            lk = str(key).lower()
            if all(f in lk for f in fragments) and isinstance(val, (int, float)) and not isinstance(val, bool):
                return val
        for val in obj.values():
            found = _find_number_by_key_fragments(val, fragments)
            if found is not None:
                return found
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            found = _find_number_by_key_fragments(item, fragments)
            if found is not None:
                return found
    return None


def _naive_series(train: list[float], horizon: int) -> list[float]:
    if not train:
        raise ValueError("naive forecast requires at least one observation")
    return [float(train[-1])] * int(horizon)


def _normalise_forecast_list(raw: Any, horizon: int, train: list[float]) -> list[float]:
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return [float(raw)] * int(horizon)
    series = _series_from_value(raw)
    if not series:
        return _naive_series(train, horizon)
    if len(series) >= horizon:
        return series[: int(horizon)]
    return series + [series[-1]] * (int(horizon) - len(series))


def _local_naive_metrics(history: list[float], min_train: int, horizon: int, forecast_fn=None) -> dict:
    """Rolling-origin naive metrics in API-shaping layer (mae hand-checkable)."""
    forecasts: list[float] = []
    actuals: list[float] = []
    origins: list[dict] = []
    for origin in range(int(min_train), len(history) - int(horizon) + 1):
        train = [float(x) for x in history[:origin]]
        acts = [float(x) for x in history[origin:origin + int(horizon)]]
        if forecast_fn is not None:
            preds = _normalise_forecast_list(forecast_fn(list(train)), int(horizon), train)
        else:
            preds = _naive_series(train, int(horizon))
        origins.append({"origin": origin, "predictions": preds, "actuals": acts})
        forecasts.extend(preds)
        actuals.extend(acts)
    n = len(actuals)
    if n == 0:
        return {"mae": None, "rmse": None, "bias": None, "mape": None, "n": 0,
                "forecasts": [], "actuals": [], "origins": origins,
                "warning": "insufficient history for rolling-origin backtest"}
    errors = [f - a for f, a in zip(forecasts, actuals)]
    mae = math.fsum(abs(e) for e in errors) / n
    rmse = math.sqrt(math.fsum(e * e for e in errors) / n)
    bias = math.fsum(errors) / n
    pct = [abs(e) / abs(a) for e, a in zip(errors, actuals) if a != 0.0]
    mape = (math.fsum(pct) / len(pct)) if pct else None
    return {"mae": float(mae), "rmse": float(rmse), "bias": float(bias),
            "mape": (float(mape) if mape is not None else None), "n": int(n),
            "forecasts": forecasts, "actuals": actuals, "origins": origins}


def _dict_sum_numbers(value: Any) -> Optional[float]:
    if isinstance(value, dict) and value:
        total = 0.0
        seen = False
        for v in value.values():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                total += float(v)
                seen = True
        return total if seen else None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


def _record_component(rec: dict, scalar_keys: tuple[str, ...], by_level_keys: tuple[str, ...]) -> Optional[float]:
    for key in scalar_keys:
        val = rec.get(key)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return float(val)
    for key in by_level_keys:
        total = _dict_sum_numbers(rec.get(key))
        if total is not None:
            return total
    return None


def _record_opening_total(rec: dict) -> Optional[float]:
    val = _record_component(
        rec,
        ("opening_total", "opening", "opening_headcount", "headcount", "total_headcount"),
        ("opening_by_level", "opening_by_level_totals"),
    )
    return val


def _local_turnover_pooled(records: list) -> dict:
    """Pooled turnover rates from aggregate records (API shaping only)."""
    total_opening = 0.0
    voluntary = 0.0
    involuntary = 0.0
    retirement = 0.0
    total_exits = 0.0
    usable = 0
    for rec in records or []:
        if not isinstance(rec, dict):
            continue
        opening = _record_opening_total(rec)
        if opening is None or opening <= 0:
            continue
        usable += 1
        total_opening += float(opening)
        vol = _record_component(rec, ("voluntary_exits", "voluntary_exit", "voluntary_turnover_count"),
                                 ("voluntary_exits_by_level",))
        inv = _record_component(rec, ("involuntary_exits", "involuntary_exit"),
                                 ("involuntary_exits_by_level",))
        ret = _record_component(rec, ("retirements", "retirement_exits", "retirement"),
                                 ("retirement_exits_by_level", "retirements_by_level"))
        tot = _record_component(rec, ("total_exits", "exits", "exit_count"),
                                 ("total_exits_by_level",))
        voluntary += float(vol or 0.0)
        involuntary += float(inv or 0.0)
        retirement += float(ret or 0.0)
        if tot is not None:
            total_exits += float(tot)
        else:
            total_exits += float(vol or 0.0) + float(inv or 0.0) + float(ret or 0.0)

    def _rate(num: float):
        return (num / total_opening) if total_opening > 0 else None

    warnings: list[str] = []
    if usable == 0 or total_opening <= 0:
        warnings.append(
            "insufficient data: no usable records with positive opening headcount; "
            "turnover parameters cannot be estimated"
        )
    elif usable < 2:
        warnings.append(
            "limited data: only one usable record; pooled estimate has insufficient history"
        )
    return {
        "opening_total": float(total_opening) if usable else 0.0,
        "total_opening": float(total_opening) if usable else 0.0,
        "voluntary_exits": float(voluntary),
        "involuntary_exits": float(involuntary),
        "retirement_exits": float(retirement),
        "total_exits": float(total_exits),
        "voluntary_turnover_rate": _rate(voluntary),
        "involuntary_turnover_rate": _rate(involuntary),
        "retirement_rate": _rate(retirement),
        "total_exit_rate": _rate(total_exits),
        "turnover_rate": _rate(total_exits),
        "n_records": len(records or []),
        "usable_records": int(usable),
        "warnings": warnings,
    }


def _enriched_turnover_records(records: list) -> list:
    out: list = []
    for rec in records or []:
        if not isinstance(rec, dict):
            out.append(rec)
            continue
        nr = dict(rec)
        opening = _record_opening_total(rec)
        if opening is not None:
            nr.setdefault("opening_total", opening)
            nr.setdefault("opening", opening)
        vol = _record_component(rec, ("voluntary_exits",), ("voluntary_exits_by_level",))
        if vol is not None:
            nr.setdefault("voluntary_exits", vol)
        inv = _record_component(rec, ("involuntary_exits",), ("involuntary_exits_by_level",))
        if inv is not None:
            nr.setdefault("involuntary_exits", inv)
        ret = _record_component(rec, ("retirements", "retirement_exits"),
                                 ("retirement_exits_by_level", "retirements_by_level"))
        if ret is not None:
            nr.setdefault("retirements", ret)
            nr.setdefault("retirement_exits", ret)
        tot = _record_component(rec, ("total_exits", "exits"), ("total_exits_by_level",))
        if tot is not None:
            nr.setdefault("total_exits", tot)
        out.append(nr)
    return out


def _flow_dict(container: dict, keys: tuple[str, ...]) -> Optional[dict]:
    for key in keys:
        val = container.get(key)
        if isinstance(val, dict):
            return {str(k): _num(v) for k, v in val.items()}
    return None


def _check_closing_dict(label: str, opening: dict, closing: dict, flows: dict, errors: list) -> None:
    if not opening or not closing or not flows:
        return
    levels = set(opening.keys()) | set(closing.keys())
    for level in sorted(levels):
        expected = float(opening.get(level, 0.0))
        for name, fdict in flows.items():
            if name in ("hires", "promotions_in"):
                expected += float(fdict.get(level, 0.0))
            elif name == "promotions_out":
                expected -= float(fdict.get(level, 0.0))
            else:
                expected -= float(fdict.get(level, 0.0))
        actual = closing.get(level)
        if actual is None:
            continue
        if abs(float(actual) - expected) > 1e-6:
            errors.append(f"{label}[{level!r}] closing {float(actual)} does not equal "
                          f"opening - exits + hires ({expected})")


def _local_contract_errors(payload: Any) -> list[str]:
    """Closing-arithmetic checks only (never invents schema requirements)."""
    errors: list[str] = []
    if not isinstance(payload, dict):
        return errors

    def flows_for(container: dict) -> dict:
        flows: dict[str, dict] = {}
        total_exits = _flow_dict(container, ("total_exits_by_level", "exits_by_level"))
        if total_exits is not None:
            flows["total_exits"] = total_exits
        else:
            for name, keys in (
                ("voluntary", ("voluntary_exits_by_level", "voluntary_by_level")),
                ("involuntary", ("involuntary_exits_by_level", "involuntary_by_level")),
                ("retirement", ("retirement_exits_by_level", "retirements_by_level", "retirement_by_level")),
            ):
                fdict = _flow_dict(container, keys)
                if fdict is not None:
                    flows[name] = fdict
        hires = _flow_dict(container, ("hires_by_level", "hires_by_level_totals", "recruitment_by_level"))
        if hires is not None:
            flows["hires"] = hires
        pin = _flow_dict(container, ("promotions_in_by_level",))
        if pin is not None:
            flows["promotions_in"] = pin
        pout = _flow_dict(container, ("promotions_out_by_level",))
        if pout is not None:
            flows["promotions_out"] = pout
        return flows

    def check_container(container: Any, label: str) -> None:
        if not isinstance(container, dict):
            return
        opening = container.get("opening_by_level")
        closing = container.get("closing_by_level")
        if isinstance(opening, dict) and isinstance(closing, dict):
            flows = flows_for(container)
            # Only arithmetically check when both exits and hires are described.
            has_exits = any(k in flows for k in ("total_exits", "voluntary", "involuntary", "retirement"))
            if has_exits and "hires" in flows:
                _check_closing_dict(
                    label, {str(k): _num(v) for k, v in opening.items()},
                    {str(k): _num(v) for k, v in closing.items()}, flows, errors,
                )
        # Closing-total consistency with closing_by_level.
        closing_total = container.get("closing_total")
        if isinstance(closing, dict) and isinstance(closing_total, (int, float)) and not isinstance(closing_total, bool):
            summed = sum(_num(v) for v in closing.values())
            if abs(summed - float(closing_total)) > 1e-6:
                errors.append(f"{label}.closing_total {float(closing_total)} does not equal "
                              f"sum(closing_by_level) ({summed})")
        # Single-row style arithmetic: opening - exits + hires == closing.
        opening_one = None
        for key in ("opening", "opening_total", "opening_headcount"):
            if isinstance(container.get(key), (int, float)):
                opening_one = float(container[key])
                break
        closing_one = None
        for key in ("closing", "closing_headcount"):
            if isinstance(container.get(key), (int, float)):
                closing_one = float(container[key])
                break
        if opening_one is not None and closing_one is not None:
            exits_one = None
            for key in ("total_exits", "exits", "exit_count"):
                if isinstance(container.get(key), (int, float)):
                    exits_one = float(container[key])
                    break
            if exits_one is None:
                parts = []
                for key in ("voluntary_exits", "involuntary_exits", "retirements", "retirement_exits"):
                    if isinstance(container.get(key), (int, float)):
                        parts.append(float(container[key]))
                if parts:
                    exits_one = sum(parts)
            hires_one = container.get("hires") if isinstance(container.get("hires"), (int, float)) else None
            pin_one = container.get("promotions_in") if isinstance(container.get("promotions_in"), (int, float)) else 0.0
            pout_one = container.get("promotions_out") if isinstance(container.get("promotions_out"), (int, float)) else 0.0
            if exits_one is not None and hires_one is not None:
                expected = opening_one - exits_one + float(hires_one) + float(pin_one or 0) - float(pout_one or 0)
                if abs(closing_one - expected) > 1e-6:
                    errors.append(f"{label} closing {closing_one} does not equal "
                                  f"opening - exits + hires ({expected})")

    check_container(payload, "payload")
    for coll_key in ("periods", "records", "rows", "movements", "entries"):
        coll = payload.get(coll_key)
        if isinstance(coll, list):
            for idx, item in enumerate(coll):
                check_container(item, f"{coll_key}[{idx}]")
    # De-duplicate preserving order.
    seen: set[str] = set()
    out: list[str] = []
    for err in errors:
        if err not in seen:
            seen.add(err)
            out.append(err)
    return out


def _validate_report_kind(kind: str) -> str:
    clean = str(kind or "").strip().lower()
    if clean not in REPORT_KIND_SET:
        raise HTTPException(
            status_code=404,
            detail=f"unknown report kind '{kind}': must be one of {list(REPORT_KINDS)}",
        )
    return clean


def _extract_report_html(result: Any) -> str:
    if isinstance(result, str):
        return result
    if isinstance(result, bytes):
        return result.decode("utf-8", errors="replace")
    converted = _obj_to_dict(result)
    if isinstance(converted, dict):
        for key in ("html", "report_html", "report", "text", "content", "body"):
            val = converted.get(key)
            if isinstance(val, str) and val:
                return val
        return "<pre>" + _html.escape(json.dumps(converted, ensure_ascii=False, indent=2)) + "</pre>"
    return "<pre>" + _html.escape(str(result)) + "</pre>"


def _ensure_report_print_disclaimer(text: str, kind: str) -> str:
    out = str(text or "")
    if "@media print" not in out:
        style = "<style>@media print { .no-print { display: none !important; } body { background: #fff; } }</style>"
        lower = out.lower()
        idx = lower.find("</head>")
        if idx >= 0:
            out = out[:idx] + style + out[idx:]
        else:
            out = style + out
    if kind == "ee" and EE_DISCLAIMER not in out:
        snippet = f'<p class="disclaimer"><strong>Disclaimer:</strong> {_html.escape(EE_DISCLAIMER)}</p>'
        lower = out.lower()
        idx = lower.rfind("</body>")
        if idx >= 0:
            out = out[:idx] + snippet + out[idx:]
        else:
            out = out + snippet
    return out


def _fallback_report_snippet(kind: str, sections: Any) -> str:
    disclaimer = EE_DISCLAIMER if kind == "ee" else REPORT_DISCLAIMER
    sections_text = ""
    if sections:
        try:
            sections_text = json.dumps(_jsonable(sections), ensure_ascii=False, indent=2)
        except Exception:
            sections_text = str(sections)
    return (
        f"<h1>EquityLens report: {_html.escape(kind)}</h1>"
        "<p class=\"muted\">Report builder module unavailable; showing a "
        "print-friendly placeholder generated by the app layer. "
        "Descriptive aggregate planning information only.</p>"
        + (f"<pre>{_html.escape(sections_text)}</pre>" if sections_text else "")
        + f'<p class="disclaimer"><strong>Disclaimer:</strong> {_html.escape(disclaimer)}</p>'
    )


def _call_build_report(kind: str, sections: dict) -> str:
    """Call the reports builder's build_report defensively -> HTML.

    The landed module is ``equitylens.reports.builder``; the
    ``reportstype`` spelling is also tried so either layout works.
    """
    fn = None
    tried: list[str] = []
    for module_name in ("equitylens.reports.builder", "equitylens.reportstype.builder",
                        "equitylens.reporting.builder"):
        tried.append(module_name)
        mod = _load_optional_module(module_name)
        if mod is None:
            continue
        candidate = getattr(mod, "build_report", None) or getattr(mod, "build", None)
        if callable(candidate):
            fn = candidate
            break
    if fn is None:
        raise HTTPException(
            status_code=503,
            detail=f"build_report unavailable (tried modules: {', '.join(tried)})",
        )
    clean_sections = {str(k): v for k, v in (sections or {}).items() if str(k) != "kind"}
    attempts: list = []
    if clean_sections:
        attempts.append(((kind,), dict(clean_sections)))
        attempts.append(((kind, dict(clean_sections)), {}))
        attempts.append(((), _filter_kwargs(fn, {"kind": kind, **clean_sections})))
    attempts.append(((kind,), {}))
    attempts.append(((), {"kind": kind}))
    attempts.append(((kind, {}), {}))
    last_exc = None
    for args, kwargs in attempts:
        try:
            result = fn(*args, **kwargs)
            return _ensure_report_print_disclaimer(_extract_report_html(result), kind)
        except TypeError as exc:
            last_exc = exc
            continue
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    raise HTTPException(
        status_code=503,
        detail=f"build_report could not be called with supported signatures: {last_exc}",
    )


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
    # Per-app EE disclosure query budget: persistent (survives restarts,
    # Agent 6 v0.3) with in-memory fallback; bounds repeated-query
    # differencing (see PRIVACY.md residual risks).
    ee_query_budget = None
    if PersistentQueryBudget is not None:
        try:
            ee_query_budget = PersistentQueryBudget(str(db_module.get_db_path()))
        except Exception:
            ee_query_budget = None
    if ee_query_budget is None and QueryBudget is not None:
        ee_query_budget = QueryBudget()

    try:
        db_module.init_db()
    except Exception:
        # DB will be (re)initialised lazily on first use; don't crash boot.
        pass

    # --- v0.3 optional auth + HTTP guard (Agent 7 integration)--------------
    # Host allow-list (421), CSRF origin check (403), security headers.
    # Optional authentication is OFF unless EQUITYLENS_REQUIRE_AUTH=1.
    _login_limiter = LoginRateLimiter(max_attempts=5, window_seconds=300) if LoginRateLimiter else None
    _auth_store_cache: dict[str, Any] = {}

    def _get_auth_store() -> Any:
        path = str(db_module.get_db_path())
        if path not in _auth_store_cache:
            _auth_store_cache[path] = AuthStore(path)
        return _auth_store_cache[path]

    def _auth_required() -> bool:
        return os.environ.get("EQUITYLENS_REQUIRE_AUTH", "").lower() in ("1", "true", "yes")

    def _allowed_hosts() -> tuple[str, ...]:
        raw = os.environ.get("EQUITYLENS_ALLOWED_HOSTS", "")
        vals = tuple(v.strip() for v in raw.split(",") if v.strip())
        return vals or ("127.0.0.1", "localhost", "[::1]")

    def _session_token(request: Request) -> str:
        tok = request.headers.get("x-session-token", "")
        if not tok:
            auth = request.headers.get("authorization", "")
            if auth.lower().startswith("bearer "):
                tok = auth[7:].strip()
        return tok

    _AUTH_EXEMPT = {"/api/health", "/api/auth/login", "/api/auth/logout"}

    if apply_security_headers is not None and is_allowed_host is not None and csrf_allows is not None:
        @app.middleware("http")
        async def security_middleware(request: Request, call_next):
            host = request.headers.get("host")
            if not is_allowed_host(host, _allowed_hosts()):
                return apply_security_headers(JSONResponse({"detail": "host not allowed"}, status_code=421))
            if request.method.upper() not in ("GET", "HEAD", "OPTIONS"):
                if not csrf_allows(
                    request.method,
                    request.headers.get("origin"),
                    host,
                    referer=request.headers.get("referer"),
                    allowed_hosts=_allowed_hosts(),
                ):
                    return apply_security_headers(JSONResponse({"detail": "cross-origin request rejected"}, status_code=403))
            if (
                _auth_required()
                and AuthStore is not None
                and request.url.path.startswith("/api/")
                and request.url.path not in _AUTH_EXEMPT
            ):
                tok = _session_token(request)
                if not tok or _get_auth_store().validate_session(tok) is None:
                    return apply_security_headers(JSONResponse({"detail": "authentication required"}, status_code=401))
            response = await call_next(request)
            return apply_security_headers(response)

    @app.post("/api/auth/login")
    async def auth_login(body: LoginIn, request: Request):
        if AuthStore is None or _login_limiter is None:
            raise HTTPException(status_code=503, detail="auth unavailable")
        client = request.client.host if request.client else "unknown"
        key = f"{body.username.strip().lower()}|{client}"
        if not _login_limiter.allow(key):
            raise HTTPException(status_code=429, detail="too many attempts")
        token = _get_auth_store().authenticate(body.username, body.password)
        if token is None:
            _login_limiter.record_failure(key)
            raise HTTPException(status_code=401, detail="invalid credentials")
        _login_limiter.record_success(key)
        return {"session_token": token}

    @app.post("/api/auth/logout")
    async def auth_logout(request: Request):
        if AuthStore is not None:
            tok = _session_token(request)
            if tok:
                _get_auth_store().revoke_session(tok)
        return {"status": "ok"}

    # -- Pages ---------------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request):
        context = {"request": request, "version": VERSION, "min_group": MIN_GROUP_SIZE}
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
            # v0.3 correlated-shock pass-through: only when the installed
            # SimulationConfig actually accepts a "shock" field. The
            # value is converted to shocks.ShockConfig when available;
            # any conversion problem ignores the shock safely (a plain
            # {} must never break an otherwise valid simulation).
            if getattr(body, "shock", None) is not None:
                _accepts_shock = False
                try:
                    _sig = inspect.signature(cfg_cls)
                    _params = _sig.parameters
                    _accepts_shock = ("shock" in _params) or any(
                        p.kind == inspect.Parameter.VAR_KEYWORD for p in _params.values()
                    )
                except (TypeError, ValueError):
                    _accepts_shock = False
                if _accepts_shock:
                    _shock_value: Any = body.shock
                    if isinstance(body.shock, dict):
                        _shock_value = body.shock
                        _shocks_mod = _load_optional_module("equitylens.stats.shocks")
                        _shock_cls = (
                            getattr(_shocks_mod, "ShockConfig", None)
                            if _shocks_mod is not None else None
                        ) or getattr(mc, "ShockConfig", None)
                        if _shock_cls is not None:
                            try:
                                _shock_value = _construct(_shock_cls, dict(body.shock))
                            except Exception:
                                _shock_value = body.shock
                    cfg_kwargs["shock"] = _shock_value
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
                                 "promotion_sd_fraction", "negbin_dispersion", "shock")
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
            visible = {g: c for g, c in groups.items() if c >= threshold}
            visible_total = sum(visible.values())
            suppressed_here = len(groups) - len(visible)
            disclosed: dict[str, Any] = {}
            for group, count in visible.items():
                share = count / visible_total
                entry: dict[str, Any] = {
                    "count": count,
                    "representation_share": share,  # legacy descriptive share
                    "workforce_share": None if suppressed_here else share,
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
                    tp = _num(target_percent)
                    entry["target_percent"] = tp
                    entry["target_share"] = tp / 100.0
                    if not suppressed_here:
                        any_target_match = True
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
                    "and cannot be used for workforce target gaps."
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
                "No matching target on a fully disclosed level. Check sector, level, group and suppression."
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
            if not path.is_file() or path.suffix != ".db":
                # Skip .meta.json sidecars and any non-backup files.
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

    # -- v0.3 Stress testing -----------------------------------------------------

    @app.get("/api/stress/presets")
    async def stress_presets():
        mod = _load_engine("equitylens.core.stress")
        names, details = _presets_listing(mod)
        return {"presets": names, "names": names, "available": names, "details": details}

    @app.post("/api/stress")
    async def stress_run(body: StressIn):
        mod = _load_engine("equitylens.core.stress")
        _names, details = _presets_listing(mod)
        if body.preset:
            found, preset_dict = _find_preset(details, body.preset)
            if not found:
                raise HTTPException(
                    status_code=422,
                    detail=f"unknown stress preset '{body.preset}': available presets are {_names}",
                )
        else:
            preset_dict = {}
        stress_dict: dict[str, Any] = dict(preset_dict)
        if isinstance(body.stress, dict):
            stress_dict.update(body.stress)

        opening_source = body.opening_by_level or body.opening or {}
        workforce_mod = _load_engine("equitylens.core.workforce")
        try:
            engine_periods = _periods_to_engine(workforce_mod, body.periods or [PeriodIn()])
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        opening_dict = _opening_dict(opening_source)

        # Financial assumptions (engine object when constructible, else the
        # validated model/dict — run_stress_test variants tolerate both).
        fa_model = body.financial_assumptions or FinancialAssumptionsIn()
        fa_engine: Any = None
        try:
            fin_mod = _load_engine("equitylens.core.financial")
            fa_engine = _financial_assumptions_to_engine(fin_mod, fa_model)
        except HTTPException:
            fa_engine = fa_model
        except Exception:
            fa_engine = fa_model

        # Stress assumptions object (filtered to the dataclass when present).
        stress_obj: Any = stress_dict
        stress_cls = getattr(mod, "StressAssumptions", None)
        if stress_cls is not None and isinstance(stress_dict, dict):
            try:
                stress_obj = _construct(stress_cls, dict(stress_dict))
            except Exception:
                stress_obj = stress_dict

        run_fn = getattr(mod, "run_stress_test", None) or getattr(mod, "run_stress", None)
        report: Any = None
        if callable(run_fn):
            attempts = [
                ((opening_dict, engine_periods, fa_engine, stress_obj), {}),
                ((opening_dict, engine_periods, stress_obj), {}),
                ((opening_dict, engine_periods, fa_engine), {"stress": stress_obj}),
            ]
            full_kwargs = {
                "opening": opening_dict, "opening_by_level": opening_dict,
                "base_periods": engine_periods, "periods": engine_periods,
                "base_financial": fa_engine, "financial": fa_engine,
                "financial_assumptions": fa_engine, "financials": fa_engine,
                "stress": stress_obj, "assumptions": stress_obj,
                "stress_assumptions": stress_obj,
            }
            attempts.append(((), _filter_kwargs(run_fn, full_kwargs)))
            last_exc = None
            for args, kwargs in attempts:
                try:
                    report = run_fn(*args, **kwargs)
                    break
                except TypeError as exc:
                    last_exc = exc
                    continue
                except ValueError as exc:
                    raise HTTPException(status_code=422, detail=str(exc)) from exc
            if report is None:
                raise HTTPException(
                    status_code=503,
                    detail=f"run_stress_test could not be called with supported signatures: {last_exc}",
                )
            out = _obj_to_dict(report)
            if not isinstance(out, dict) or not out:
                out = {"result": _jsonable(report)}
        else:
            apply_fn = getattr(mod, "apply_stress", None)
            if not callable(apply_fn):
                raise HTTPException(status_code=503, detail="run_stress_test/apply_stress unavailable in equitylens.core.stress")
            # Fallback composition: stress the periods, forecast both paths.
            try:
                stressed_periods = _call_adaptive(
                    apply_fn,
                    primary_args=(engine_periods, stress_obj),
                    fallbacks=[
                        ((stress_obj, engine_periods), {}),
                        ((), _filter_kwargs(apply_fn, {
                            "periods": engine_periods, "base_periods": engine_periods,
                            "stress": stress_obj, "assumptions": stress_obj,
                            "stress_assumptions": stress_obj,
                        })),
                    ],
                )
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            except TypeError as exc:
                raise HTTPException(status_code=503, detail=f"apply_stress could not be called: {exc}") from exc
            forecast_fn = getattr(workforce_mod, "forecast_workforce", None)
            if forecast_fn is None:
                raise HTTPException(status_code=503, detail="forecast_workforce unavailable")
            if not isinstance(stressed_periods, (list, tuple)):
                raise HTTPException(status_code=503, detail="apply_stress did not return a list of periods")

            def _series_for(periods_engine):
                res = _call_adaptive(
                    forecast_fn, primary_args=(opening_dict, list(periods_engine)),
                    fallbacks=[((), {"opening": opening_dict, "periods": list(periods_engine)})],
                )
                recs_raw = getattr(res, "records", None)
                if recs_raw is None and isinstance(res, dict):
                    recs_raw = res.get("records", [])
                series: list[float] = []
                by_level: dict = {}
                for rec in recs_raw or []:
                    d = _obj_to_dict(rec)
                    if isinstance(d.get("closing_total"), (int, float)):
                        series.append(float(d["closing_total"]))
                    elif isinstance(d.get("closing_by_level"), dict):
                        series.append(float(sum(_num(v) for v in d["closing_by_level"].values())))
                    if isinstance(d.get("closing_by_level"), dict):
                        by_level = d["closing_by_level"]
                if not series:
                    series = [float(sum(_num(v) for v in opening_dict.values()))]
                return series, by_level

            base_series, base_by_level = _series_for(engine_periods)
            stressed_series, stressed_by_level = _series_for(stressed_periods)
            n_pts = max(len(base_series), len(stressed_series))
            period_rows = []
            for i in range(n_pts):
                b_val = base_series[i] if i < len(base_series) else base_series[-1]
                s_val = stressed_series[i] if i < len(stressed_series) else stressed_series[-1]
                period_rows.append({
                    "period": i + 1,
                    "baseline_total": b_val, "stressed_total": s_val,
                    "baseline_closing_total": b_val, "stressed_closing_total": s_val,
                    "delta": s_val - b_val, "delta_total": s_val - b_val,
                })
            out = {
                "periods": period_rows,
                "baseline_series": base_series, "stressed_series": stressed_series,
                "baseline_closing_series": base_series, "stressed_closing_series": stressed_series,
                "baseline_closing_total": base_series[-1], "stressed_closing_total": stressed_series[-1],
                "baseline_final_total": base_series[-1], "stressed_final_total": stressed_series[-1],
                "delta_total": stressed_series[-1] - base_series[-1],
                "delta": stressed_series[-1] - base_series[-1],
                "baseline_closing_by_level": base_by_level,
                "stressed_closing_by_level": stressed_by_level,
            }

        # Enrichment: caller/UI-friendly aliases without hiding engine fields.
        enriched = dict(out)
        b_series, s_series = _extract_baseline_stressed_series(enriched)
        if b_series and s_series:
            enriched.setdefault("baseline_series", b_series)
            enriched.setdefault("stressed_series", s_series)
            enriched.setdefault("baseline_closing_total", b_series[-1])
            enriched.setdefault("stressed_closing_total", s_series[-1])
            enriched.setdefault("delta_total", s_series[-1] - b_series[-1])
            enriched.setdefault("delta", s_series[-1] - b_series[-1])
        if "delta_total" not in enriched:
            b_total = _find_number_by_key_fragments(enriched, ("baseline", "total"))
            if b_total is None:
                b_total = _find_number_by_key_fragments(enriched, ("baseline", "closing"))
            if b_total is None:
                b_total = _find_number_by_key_fragments(enriched, ("baseline", "final"))
            s_total = _find_number_by_key_fragments(enriched, ("stressed", "total"))
            if s_total is None:
                s_total = _find_number_by_key_fragments(enriched, ("stressed", "closing"))
            if s_total is None:
                s_total = _find_number_by_key_fragments(enriched, ("stressed", "final"))
            if s_total is None:
                e_total = _find_number_by_key_fragments(enriched, ("stress", "total"))
                if e_total is not None and "stressed" not in str(list(enriched.keys())).lower():
                    s_total = e_total
            if b_total is not None and s_total is not None:
                enriched.setdefault("baseline_closing_total", _num(b_total))
                enriched.setdefault("stressed_closing_total", _num(s_total))
                enriched.setdefault("delta_total", _num(s_total) - _num(b_total))
                enriched.setdefault("delta", _num(s_total) - _num(b_total))
        if "delta" not in enriched and "delta_total" in enriched:
            enriched["delta"] = enriched["delta_total"]
        if "delta_total" not in enriched and "delta" in enriched:
            enriched["delta_total"] = enriched["delta"]
        enriched.setdefault("preset", body.preset)
        enriched.setdefault("stress", _jsonable(stress_dict))
        enriched.setdefault("assumptions", _jsonable(stress_obj))
        return enriched

    # -- v0.3 Backtesting / calibration ------------------------------------------

    @app.post("/api/backtest")
    async def backtest_run(body: BacktestIn):
        history = [float(x) for x in (body.history or [])]
        if not history:
            raise HTTPException(status_code=422, detail="history must be a non-empty list of numbers")
        if len(history) <= int(body.min_train):
            raise HTTPException(
                status_code=422,
                detail="history must contain more observations than min_train for a rolling-origin backtest",
            )
        if len(history) - int(body.min_train) < int(body.horizon):
            raise HTTPException(
                status_code=422,
                detail="history is too short for min_train + horizon rolling origins",
            )
        mod = _load_engine("equitylens.stats.calibration")
        naive_fn = getattr(mod, "naive_forecast", None)

        def _forecast_fn(train: list[float], horizon_arg=None, *args, **kwargs) -> list[float]:
            # Engines call forecast_fn(train), forecast_fn(train, horizon)
            # or forecast_fn(train, horizon=...) — accept all shapes.
            _horizon = horizon_arg
            if _horizon is None:
                for _key in ("horizon", "steps", "forecast_horizon"):
                    if kwargs.get(_key) is not None:
                        _horizon = kwargs.get(_key)
                        break
            if _horizon is None:
                _horizon = int(body.horizon)
            try:
                _horizon = int(_horizon)
            except Exception:
                _horizon = int(body.horizon)
            if callable(naive_fn):
                attempts = [
                    ((list(train), int(_horizon)), {}),
                    ((list(train),), {}),
                    ((), {"history": list(train), "horizon": int(_horizon)}),
                    ((), {"train": list(train), "horizon": int(_horizon)}),
                    ((), _filter_kwargs(naive_fn, {
                        "history": list(train), "train": list(train),
                        "values": list(train), "series": list(train),
                        "horizon": int(_horizon), "steps": int(_horizon),
                        "forecast_horizon": int(_horizon),
                    })),
                ]
                last_exc = None
                for args, kwargs2 in attempts:
                    try:
                        return _normalise_forecast_list(naive_fn(*args, **kwargs2), int(_horizon), train)
                    except TypeError as exc:
                        last_exc = exc
                        continue
                    except ValueError:
                        break
                # Fall through to the local naive definition.
                _ = last_exc
            return _naive_series(train, int(_horizon))

        naive_metrics = _local_naive_metrics(history, int(body.min_train), int(body.horizon), _forecast_fn)

        rolling: Any = None
        rolling_fn = getattr(mod, "rolling_origin_backtest", None)
        if callable(rolling_fn):
            full_kwargs = {
                "history": history, "values": history, "series": history, "data": history,
                "forecast_fn": _forecast_fn, "forecaster": _forecast_fn,
                "forecast_function": _forecast_fn, "model_fn": _forecast_fn,
                "min_train": int(body.min_train), "min_train_size": int(body.min_train),
                "initial_train": int(body.min_train), "train_size": int(body.min_train),
                "horizon": int(body.horizon), "horizon_steps": int(body.horizon),
                "steps": int(body.horizon), "forecast_horizon": int(body.horizon),
            }
            attempts = [
                ((history, _forecast_fn, int(body.min_train), int(body.horizon)), {}),
                ((history, _forecast_fn), {"min_train": int(body.min_train), "horizon": int(body.horizon)}),
                ((), _filter_kwargs(rolling_fn, full_kwargs)),
                ((history, _forecast_fn), {}),
            ]
            last_exc = None
            seen_attempts = set()
            for args, kwargs in attempts:
                sig_key = (len(args), tuple(sorted(kwargs.keys())))
                if sig_key in seen_attempts and args:
                    continue
                seen_attempts.add(sig_key)
                try:
                    rolling = rolling_fn(*args, **kwargs)
                    break
                except TypeError as exc:
                    last_exc = exc
                    continue
                except ValueError as exc:
                    raise HTTPException(status_code=422, detail=str(exc)) from exc
            if rolling is None:
                rolling = dict(naive_metrics)
                rolling["note"] = f"rolling_origin_backtest signature not matched ({last_exc}); naive rolling-origin computed by the API layer"
        else:
            rolling = dict(naive_metrics)

        rolling_dict = _obj_to_dict(rolling) if not isinstance(rolling, (list, tuple)) else {"origins": _jsonable(rolling)}
        if not isinstance(rolling_dict, dict):
            rolling_dict = {"result": rolling_dict}

        out_of_sample: Any = None
        oos_fn = (
            getattr(mod, "out_of_sample_evaluation", None)
            or getattr(mod, "out_of_sample_metrics", None)
            or getattr(mod, "evaluate_out_of_sample", None)
        )
        if callable(oos_fn):
            full_kwargs = {
                "history": history, "values": history, "series": history,
                "forecast_fn": _forecast_fn, "forecaster": _forecast_fn,
                "min_train": int(body.min_train), "min_train_size": int(body.min_train),
                "initial_train": int(body.min_train),
                "horizon": int(body.horizon), "forecast_horizon": int(body.horizon),
            }
            for args, kwargs in [
                ((history, _forecast_fn, int(body.min_train), int(body.horizon)), {}),
                ((history, _forecast_fn), {"min_train": int(body.min_train), "horizon": int(body.horizon)}),
                ((), _filter_kwargs(oos_fn, full_kwargs)),
            ]:
                try:
                    out_of_sample = _obj_to_dict(oos_fn(*args, **kwargs))
                    break
                except TypeError:
                    continue
                except ValueError as exc:
                    raise HTTPException(status_code=422, detail=str(exc)) from exc
        if out_of_sample is None:
            out_of_sample = {k: naive_metrics.get(k) for k in ("mae", "rmse", "bias", "mape", "n")}

        # Prediction-interval coverage needs interval bounds, which a naive
        # point forecast does not supply; call the engine only when its
        # signature can be satisfied from point forecasts/actuals alone.
        pic_value: Any = None
        pic_fn = getattr(mod, "prediction_interval_coverage", None)
        if callable(pic_fn):
            try:
                sig = inspect.signature(pic_fn)
                param_names = [p for p in sig.parameters.values()
                               if p.kind not in (p.VAR_POSITIONAL, p.VAR_KEYWORD)]
                required = [p.name for p in param_names if p.default is inspect.Parameter.empty]
                lowerish = [n for n in required if any(t in n.lower() for t in ("lower", "upper", "bound", "quantile", "interval", "alpha"))]
                if not lowerish:
                    candidate_kwargs = _filter_kwargs(pic_fn, {
                        "actuals": naive_metrics.get("actuals") or [],
                        "forecasts": naive_metrics.get("forecasts") or [],
                        "y_true": naive_metrics.get("actuals") or [],
                        "y_pred": naive_metrics.get("forecasts") or [],
                    })
                    if candidate_kwargs:
                        pic_value = _jsonable(pic_fn(**candidate_kwargs))
            except Exception:
                pic_value = None
        if pic_value is None:
            pic_value = {"coverage": None, "note": "naive point forecasts supply no prediction interval; coverage not computed"}

        data_quality: Any = None
        dq_fn = getattr(mod, "data_quality_report", None)
        if callable(dq_fn):
            for args, kwargs in [
                ((history,), {}),
                ((), _filter_kwargs(dq_fn, {"history": history, "values": history, "series": history, "data": history})),
            ]:
                try:
                    data_quality = _obj_to_dict(dq_fn(*args, **kwargs))
                    break
                except Exception:
                    continue

        # Top-level metrics prefer the engine rolling-origin result, then naive.
        def _metric(source: dict, key: str):
            val = source.get(key) if isinstance(source, dict) else None
            return val if val is not None else naive_metrics.get(key)

        response: dict[str, Any] = {
            "rolling_origin": rolling_dict,
            "out_of_sample": out_of_sample,
            "naive": {k: naive_metrics.get(k) for k in ("mae", "rmse", "bias", "mape", "n", "forecasts", "actuals", "origins")},
            "naive_comparison": {k: naive_metrics.get(k) for k in ("mae", "rmse", "bias", "mape", "n")},
            "prediction_interval_coverage": pic_value,
            "mae": _metric(rolling_dict, "mae"),
            "rmse": _metric(rolling_dict, "rmse"),
            "bias": _metric(rolling_dict, "bias"),
            "mape": _metric(rolling_dict, "mape"),
            "n": _metric(rolling_dict, "n"),
            "min_train": int(body.min_train),
            "horizon": int(body.horizon),
            "n_history": len(history),
        }
        if data_quality is not None:
            response["data_quality"] = data_quality
            response["data_quality_report"] = data_quality
        return response

    @app.post("/api/calibration/turnover-params")
    async def turnover_params(body: TurnoverParamsIn):
        mod = _load_engine("equitylens.stats.calibration")
        fn = getattr(mod, "estimate_turnover_parameters", None)
        records = list(body.records or [])
        pooled_local = _local_turnover_pooled(records)
        engine_result: Any = None
        engine_error: Any = None
        if callable(fn):
            attempts = [
                ((records,), {}),
                (( _enriched_turnover_records(records),), {}),
                ((), _filter_kwargs(fn, {"records": records})),
                ((), _filter_kwargs(fn, {"records": _enriched_turnover_records(records)})),
            ]
            for args, kwargs in attempts:
                try:
                    engine_result = fn(*args, **kwargs)
                    engine_error = None
                    break
                except Exception as exc:  # shape mismatch -> enriched/local fallback below
                    engine_error = exc
                    continue
        if engine_result is not None:
            out = _obj_to_dict(engine_result)
            if not isinstance(out, dict):
                out = {"result": out}
        else:
            # Module present but its estimator could not consume these
            # records (or is absent as a named function): return the
            # pooled API-layer estimate rather than a bare failure.
            out = dict(pooled_local)
            if engine_error is not None:
                out["note"] = f"estimate_turnover_parameters unavailable for these records ({engine_error}); pooled estimate computed by the API layer"
        # Alias enrichment so clients find pooled rates under stable names.
        if isinstance(out, dict):
            out.setdefault("pooled", pooled_local)
            for key in ("voluntary_turnover_rate", "involuntary_turnover_rate",
                        "retirement_rate", "total_exit_rate", "turnover_rate",
                        "opening_total", "total_opening", "usable_records", "n_records"):
                if out.get(key) is None and pooled_local.get(key) is not None:
                    out[key] = pooled_local.get(key)
            warnings_val = out.get("warnings")
            warnings_list: list = []
            if isinstance(warnings_val, list):
                warnings_list = list(warnings_val)
            elif warnings_val is not None:
                warnings_list = [warnings_val]
            blob = " ".join(str(w).lower() for w in warnings_list)
            status_val = str(out.get("status") or "").lower()
            if pooled_local.get("warnings") and "insufficient" not in blob and "limited" not in blob and "insufficient" not in status_val:
                warnings_list.extend(pooled_local["warnings"])
            if warnings_list:
                out["warnings"] = warnings_list
            out.setdefault("n_records", len(records))
        return out

    # -- v0.3 Interoperability -------------------------------------------------------

    @app.get("/api/interop/contract")
    async def interop_contract():
        mod = _load_engine("equitylens.interop.contracts")
        version_val = None
        for attr in ("CONTRACT_VERSION", "EXPORT_SCHEMA_VERSION", "SCHEMA_VERSION", "VERSION", "CONTRACT_SCHEMA_VERSION"):
            val = getattr(mod, attr, None)
            if val is not None and not callable(val):
                version_val = _jsonable(val)
                break
        supported_val = None
        for attr in ("SUPPORTED_VERSIONS", "SUPPORTED_CONTRACT_VERSIONS", "CONTRACT_VERSIONS", "VERSIONS"):
            val = getattr(mod, attr, None)
            if val is not None and not callable(val):
                supported_val = _jsonable(val)
                break
        snapshot_val = None
        for attr in ("SNAPSHOT_FIELDS", "SNAPSHOT_SCHEMA", "snapshot_fields", "snapshot_schema"):
            val = getattr(mod, attr, None)
            if val is not None and not callable(val):
                snapshot_val = _jsonable(val)
                break
        movements_val = None
        for attr in ("MOVEMENT_FIELDS", "MOVEMENTS_FIELDS", "MOVEMENT_SCHEMA", "MOVEMENTS_SCHEMA",
                     "movements_fields", "movements_schema"):
            val = getattr(mod, attr, None)
            if val is not None and not callable(val):
                movements_val = _jsonable(val)
                break
        # Derive field lists from the contract dataclasses when the
        # module exposes schemas that way (landed v0.3 layout).
        def _dataclass_fields(cls_name: str):
            cls = getattr(mod, cls_name, None)
            if cls is None or not is_dataclass(cls):
                return None
            out_fields = []
            for f in cls.__dataclass_fields__.values():
                out_fields.append({"name": f.name, "type": str(f.type)})
            return out_fields

        if snapshot_val is None:
            snapshot_val = _dataclass_fields("WorkforceSnapshotV1")
        if movements_val is None:
            movements_val = _dataclass_fields("WorkforceMovementsV1")
        known_kinds = getattr(mod, "KNOWN_KINDS", None)
        if known_kinds is not None and not callable(known_kinds):
            known_kinds = _jsonable(known_kinds)
        else:
            known_kinds = None
        if supported_val is None and version_val is not None:
            supported_val = [version_val] if not isinstance(version_val, list) else version_val
        out: dict[str, Any] = {
            "version": version_val,
            "contract_version": version_val,
            "supported": supported_val,
            "supported_versions": supported_val,
            "snapshot_schema": snapshot_val,
            "snapshot_fields": snapshot_val,
            "fields": snapshot_val,
            "movements_schema": movements_val,
            "movements_fields": movements_val,
            "known_kinds": known_kinds,
            "kinds": known_kinds,
        }
        # Whole-contract constants (e.g. INTEGRATION_CONTRACT) when present.
        for attr in ("INTEGRATION_CONTRACT", "CONTRACT", "CONTRACT_SCHEMA"):
            val = getattr(mod, attr, None)
            if isinstance(val, dict):
                out["contract"] = _jsonable(val)
                if version_val is None and isinstance(val, dict):
                    out["version"] = _jsonable(val.get("version") or val.get("schema_version"))
                    out["contract_version"] = out["version"]
                break
        return out

    @app.post("/api/interop/validate")
    async def interop_validate(body: InteropValidateIn):
        mod = _load_engine("equitylens.interop.contracts")
        fn = getattr(mod, "validate_contract", None)
        if fn is None or not callable(fn):
            raise HTTPException(status_code=503, detail="validate_contract unavailable in equitylens.interop.contracts")
        payload = body.payload
        errors: list[str] = []
        try:
            result = _call_adaptive(
                fn, primary_args=(payload,),
                fallbacks=[((), {"obj": payload}), ((), {"contract": payload}), ((), {"payload": payload})],
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if isinstance(result, bool):
            if not result:
                errors.append("contract validation failed")
        elif isinstance(result, dict):
            for key in ("errors", "issues", "problems", "messages"):
                val = result.get(key)
                if isinstance(val, list):
                    errors.extend(str(e) for e in val)
                    break
                if isinstance(val, str) and val:
                    errors.append(val)
                    break
            if not errors:
                for key in ("valid", "is_valid", "ok"):
                    if key in result and not result[key] and not errors:
                        errors.append("contract validation failed")
            if errors and result.get("valid") is True and result.get("errors") in ([], None):
                errors = []
        elif isinstance(result, (list, tuple)):
            errors.extend(str(e) for e in result)
        elif result is not None:
            text = str(result)
            if text.strip():
                errors.append(text)
        for err in _local_contract_errors(payload):
            if err not in errors:
                errors.append(err)
        version_val = None
        if isinstance(payload, dict):
            for key in ("version", "contract_version", "schema_version"):
                if payload.get(key) is not None:
                    version_val = payload.get(key)
                    break
        return {"valid": len(errors) == 0, "errors": errors, "version": _jsonable(version_val)}

    # -- v0.3 Reports ----------------------------------------------------------------------

    @app.get("/api/reports/{kind}", response_class=HTMLResponse)
    async def api_report_get(kind: str):
        clean = _validate_report_kind(kind)
        content = _call_build_report(clean, {})
        return HTMLResponse(content)

    @app.post("/api/reports/{kind}", response_class=HTMLResponse)
    async def api_report_post(kind: str, body: Optional[Any] = Body(default=None)):
        clean = _validate_report_kind(kind)
        sections: dict = {}
        if isinstance(body, dict):
            inner = body.get("sections")
            if isinstance(inner, dict):
                sections = dict(inner)
                for key, val in body.items():
                    if key != "sections":
                        sections.setdefault(str(key), val)
            else:
                sections = dict(body)
        elif body is not None:
            sections = {"data": body}
        content = _call_build_report(clean, sections)
        return HTMLResponse(content)

    @app.get("/reports/{kind}", response_class=HTMLResponse)
    async def report_page(request: Request, kind: str):
        clean = _validate_report_kind(kind)
        try:
            content = _call_build_report(clean, {})
            is_full_doc = "<html" in content.lower()[:2000]
        except HTTPException as exc:
            if exc.status_code != 503:
                raise
            content = _fallback_report_snippet(clean, {})
            is_full_doc = False
        if is_full_doc:
            return HTMLResponse(content)
        disclaimer = EE_DISCLAIMER if clean == "ee" else REPORT_DISCLAIMER
        context = {
            "request": request, "version": VERSION,
            "kind": clean, "content": content, "disclaimer": disclaimer,
        }
        try:
            return templates.TemplateResponse(request, "report.html", context)
        except TypeError:
            return templates.TemplateResponse("report.html", context)

    app.state.templates = templates
    return app


app = create_app()


def run() -> None:
    """Entry point for the `equitylens` console script (pyproject)."""
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)


if __name__ == "__main__":
    run()
