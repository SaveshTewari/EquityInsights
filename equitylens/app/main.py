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
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from typing import Annotated

from . import db as db_module

init_db = db_module.init_db  # re-exported for tests/tooling convenience

BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = Path(__file__).resolve().parents[2]
REGULATORY_BASE_DIR = PROJECT_ROOT / "regulatory_packages"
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
# App factory
# ---------------------------------------------------------------------------

def create_app() -> FastAPI:
    app = FastAPI(title="EquityLens", version=VERSION)

    static_dir = BASE_DIR / "static"
    static_dir.mkdir(parents=True, exist_ok=True)
    (BASE_DIR / "templates").mkdir(parents=True, exist_ok=True)
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")
    templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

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
        # CSV formula-injection guard.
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
            try:
                config = _construct(
                    cfg_cls,
                    cfg_kwargs,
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
    async def ee_analysis(body: EEAnalysisIn):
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
            total_level = sum(_num(c) for c in groups.values())
            disclosed: dict[str, Any] = {}
            suppressed_here = 0
            for group, count in groups.items():
                c_int = int(_num(count))
                if c_int < threshold:
                    suppressed_here += 1
                    continue  # never emit name, count or share for suppressed groups
                share = (c_int / total_level) if total_level > 0 else 0.0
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

    app.state.templates = templates
    return app


app = create_app()


def run() -> None:
    """Entry point for the `equitylens` console script (pyproject)."""
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)


if __name__ == "__main__":
    run()
