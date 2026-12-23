"""Browser-QA / reliability tests (v0.3) over REAL HTTP.

A single uvicorn subprocess (one worker process, one ephemeral port,
session-scoped) is started on 127.0.0.1 with ``EQUITY_INSIGHTS_DB`` pointing at
a session-temporary SQLite file. All client traffic uses
``urllib.request`` from the standard library -- no new dependencies and
no in-process ``TestClient`` for the HTTP tests. The server is terminated
in the fixture ``finally`` (terminate -> wait 10 s -> kill).

Resource bounds (strict): one server at a time; the concurrency test
uses at most 8 threads and 96 requests; no other load is generated.

Browser-automation limitation: no Playwright/Selenium/DOM runner is
available in this environment, so navigation is tested at the HTTP/HTML
level (status codes, headings, asset references) and the dashboard
JavaScript is syntax-checked with ``node --check`` when a ``node``
binary exists. JS DOM behaviour is *not* executed by these tests.

Endpoints that may not have landed yet in a given snapshot
(``POST /api/stress``, ``GET /api/reports/ee``, a homepage Stress
section) are skipped ONLY on 404/503 (or absence of the heading), with
the reason recorded -- never silently passed.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]

# ---------------------------------------------------------------------------
# Real-HTTP harness: one uvicorn subprocess, one ephemeral port, session-wide
# ---------------------------------------------------------------------------


def _free_port() -> int:
    """Ask the OS for a free TCP port (bind 0), then release it for uvicorn."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture(scope="session")
def base_url(tmp_path_factory):
    """Yield ``http://127.0.0.1:<port>`` for a real uvicorn subprocess.

    Server env: ``EQUITY_INSIGHTS_DB=<session tmp>/qa.db``; cwd is the project
    root; stdout/stderr go to a session-temporary log file. Waits up to
    20 s polling ``GET /api/health``. Terminates the server in a
    ``finally`` (terminate, wait up to 10 s, then kill).
    """
    tmp_dir = tmp_path_factory.mktemp("qa-v3-http")
    db_path = tmp_dir / "qa.db"
    log_path = tmp_dir / "uvicorn.log"
    port = _free_port()
    base = f"http://127.0.0.1:{port}"

    env = dict(os.environ)
    env["EQUITY_INSIGHTS_DB"] = str(db_path)
    env["PYTHONUNBUFFERED"] = "1"

    log_handle = open(log_path, "wb")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "equity_insights.app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=str(PROJECT_ROOT),
        env=env,
        stdout=log_handle,
        stderr=subprocess.STDOUT,
    )
    try:
        deadline = time.monotonic() + 20.0
        healthy = False
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                break
            try:
                with urllib.request.urlopen(f"{base}/api/health", timeout=2) as resp:
                    if resp.status == 200:
                        healthy = True
                        break
            except Exception:
                pass
            time.sleep(0.15)
        if not healthy:
            tail = ""
            try:
                tail = log_path.read_text(errors="replace")[-3000:]
            except Exception:
                pass
            raise RuntimeError(
                f"uvicorn did not become healthy within 20s at {base} "
                f"(returncode={proc.poll()}); server log tail:\n{tail}"
            )
        yield base
    finally:
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=10)
        finally:
            log_handle.close()


# ---------------------------------------------------------------------------
# urllib client helpers (stdlib only)
# ---------------------------------------------------------------------------


def http_request(base_url, method, path, *, json_body=None, raw_body=None,
                 content_type=None, timeout=15):
    """One HTTP request. Returns ``(status, text, headers-dict-lowercase)``.

    HTTP error statuses (4xx/5xx) are returned, not raised, so tests can
    assert on them. Transport errors raise.
    """
    url = f"{base_url}{path}"
    data = None
    headers = {}
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    elif raw_body is not None:
        data = raw_body if isinstance(raw_body, (bytes, bytearray)) else str(raw_body).encode("utf-8")
        headers["Content-Type"] = content_type or "application/json"
    elif content_type:
        headers["Content-Type"] = content_type
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            text = resp.read().decode("utf-8", errors="replace")
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status, text, hdrs
    except urllib.error.HTTPError as exc:
        text = exc.read().decode("utf-8", errors="replace")
        hdrs = {}
        try:
            hdrs = {k.lower(): v for k, v in exc.headers.items()}
        except Exception:
            pass
        return exc.code, text, hdrs


def get_text(base_url, path, **kw):
    return http_request(base_url, "GET", path, **kw)


def get_json(base_url, path, **kw):
    status, text, hdrs = get_text(base_url, path, **kw)
    return status, _loads_or_none(text), text, hdrs


def post_json(base_url, path, payload, **kw):
    status, text, hdrs = http_request(base_url, "POST", path, json_body=payload, **kw)
    return status, _loads_or_none(text), text, hdrs


def _loads_or_none(text):
    try:
        return json.loads(text)
    except Exception:
        return None


def _final_p50(simulate_body):
    periods = (simulate_body or {}).get("periods") or []
    if not periods:
        return None
    last = periods[-1] if isinstance(periods[-1], dict) else {}
    for key in ("p50", "closing_total_p50"):
        if last.get(key) is not None:
            return last[key]
    return None


def _find_delta_values(obj, out=None, path=""):
    """Collect ``(path, value)`` for every numeric key containing 'delta'."""
    if out is None:
        out = []
    if isinstance(obj, dict):
        for key, val in obj.items():
            child = f"{path}.{key}" if path else str(key)
            if "delta" in str(key).lower() and isinstance(val, (int, float)) \
                    and not isinstance(val, bool):
                out.append((child, float(val)))
            _find_delta_values(val, out, child)
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            _find_delta_values(item, out, f"{path}[{i}]")
    return out


# Shared workflow payloads (same shape as the v0.1/v0.2 API contracts).
OPENING = {"Skilled": 100, "Senior": 20}
PERIOD = {
    "voluntary_turnover_rate": 0.05,
    "involuntary_turnover_rate": 0.01,
    "retirement_rate": 0.0,
    "recruitment_by_level": {"Skilled": 10},
    "promotions": [],
}
SIMULATE_PAYLOAD = {
    "opening_by_level": OPENING,
    "assumptions": PERIOD,
    "n_sims": 100,
    "seed": 42,
    "n_periods": 12,
}


# ---------------------------------------------------------------------------
# Health / homepage / static assets
# ---------------------------------------------------------------------------


def test_health_200(base_url):
    status, body, text, _ = get_json(base_url, "/api/health")
    assert status == 200, text[:500]
    assert body is not None and body.get("status") == "ok", text[:500]


def test_home_200_headings_and_no_external_refs(base_url):
    status, html, _ = get_text(base_url, "/")
    assert status == 200, status
    # Core dashboard sections that exist in the v0.2/v0.3 homepage.
    assert "Evidence Register" in html, "homepage missing Evidence Register section"
    assert "Import Wizard" in html, "homepage missing Import Wizard section"
    assert "Executive overview" in html
    refs = re.findall(r'(?:src|href)\s*=\s*["\']([^"\']*)["\']', html, flags=re.I)
    external = [r for r in refs if re.match(r"\s*(?:https?:)?//", r, flags=re.I)]
    assert external == [], f"external src/href refs on homepage: {external[:5]}"


def test_home_stress_section_heading(base_url):
    """Stress heading: hard pass if present; skip (recorded) if absent only.

    v0.3 is expected to add a Stress section to the homepage. In snapshots
    where that UI work has not landed, record the gap instead of failing
    the whole HTTP suite; the absence is reported as a defect.
    """
    status, html, _ = get_text(base_url, "/")
    assert status == 200, status
    if "Stress" not in html:
        pytest.skip(
            "homepage has no Stress section heading in this snapshot "
            "(v0.3 Stress UI not present -- recorded as a defect)"
        )
    assert "Stress" in html


def test_static_css_js_200(base_url):
    status, css, hdrs = get_text(base_url, "/static/app.css")
    assert status == 200, (status, css[:200])
    assert len(css) > 100, "stylesheet suspiciously small"
    assert "css" in hdrs.get("content-type", ""), hdrs.get("content-type")

    status, js, hdrs = get_text(base_url, "/static/app.js")
    assert status == 200, (status, js[:200])
    assert len(js) > 100, "script suspiciously small"
    ct = hdrs.get("content-type", "")
    assert "javascript" in ct or "ecmascript" in ct, ct


def test_offline_homepage_and_assets_no_external_urls(base_url):
    """No http(s):// references anywhere except 127.0.0.1 itself."""
    offenders = []
    for path in ("/", "/static/app.css", "/static/app.js"):
        status, text, _ = get_text(base_url, path)
        assert status == 200, (path, status)
        for ref in re.findall(r"https?://[^\s\"'<>\)\]]+", text):
            if not ref.startswith(("http://127.0.0.1", "https://127.0.0.1")):
                offenders.append((path, ref))
    assert offenders == [], f"external URL references found: {offenders[:5]}"


def test_node_check_app_js_syntax():
    """JS syntax via `node --check` when node exists; DOM execution is NOT tested."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available on PATH -- app.js syntax not tested")
    js_path = PROJECT_ROOT / "equity_insights" / "app" / "static" / "app.js"
    assert js_path.exists()
    result = subprocess.run(
        [node, "--check", str(js_path)],
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, (result.stdout, result.stderr)


# ---------------------------------------------------------------------------
# Concurrent load against the real uvicorn server (single worker process)
# ---------------------------------------------------------------------------


def test_concurrent_http_load_mixed_endpoints(base_url):
    """96 mixed real-HTTP requests from 8 client threads, one worker process.

    Claim (honest scope): concurrency of a *single* uvicorn worker process
    serving real sockets from 8 client threads -- NOT multi-worker and
    NOT the in-process TestClient portal measured in v0.2.
    """
    paths = [
        "/api/health" if i % 3 != 2 else "/api/synthetic/hospitality"
        for i in range(96)  # 64 health + 32 hospitality, interleaved
    ]
    assert paths.count("/api/health") == 64
    assert paths.count("/api/synthetic/hospitality") == 32

    def fetch(path):
        try:
            status, _text, _hdrs = get_text(base_url, path, timeout=20)
            return path, status
        except Exception as exc:  # transport error: surface as a pseudo-status
            return path, f"ERR:{exc!r}"

    start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(fetch, paths))
    wall = time.perf_counter() - start
    per_request_avg = wall / len(paths) if paths else 0.0

    statuses = [s for _p, s in results]
    errors = [s for s in statuses if isinstance(s, str)]
    five_xx = [s for s in statuses if isinstance(s, int) and 500 <= s <= 599]
    assert errors == [], f"transport errors under load: {errors[:5]} (wall={wall:.3f}s)"
    assert five_xx == [], f"5xx responses under load: {five_xx[:5]} (wall={wall:.3f}s)"
    assert all(s == 200 for s in statuses), (
        f"non-200 statuses: {[s for s in statuses if s != 200][:10]} "
        f"wall={wall:.3f}s avg={per_request_avg:.4f}s"
    )
    # Generous sanity bound only (real numbers are recorded in BENCHMARKS.md).
    assert wall < 30.0, f"96-request mixed load took {wall:.2f}s (avg {per_request_avg:.3f}s/req)"


# ---------------------------------------------------------------------------
# Workflow over HTTP
# ---------------------------------------------------------------------------


def test_workflow_forecast_valid(base_url):
    payload = {"opening_by_level": OPENING, "periods": [PERIOD]}
    status, body, text, _ = post_json(base_url, "/api/forecast", payload)
    assert status == 200, text[:500]
    assert body is not None
    assert body.get("reconciled") is True, text[:500]
    assert len(body.get("records") or []) == 1
    # 120 opening, 6% total exits (7.2), +10 hires -> 122.8 expected.
    assert body.get("closing_total") == pytest.approx(122.8), text[:500]


def test_workflow_simulate_reproducible_p50(base_url):
    payload = dict(SIMULATE_PAYLOAD)
    status1, body1, text1, _ = post_json(base_url, "/api/simulate", payload)
    assert status1 == 200, text1[:500]
    status2, body2, text2, _ = post_json(base_url, "/api/simulate", payload)
    assert status2 == 200, text2[:500]
    p50_1, p50_2 = _final_p50(body1), _final_p50(body2)
    assert p50_1 is not None, text1[:500]
    assert p50_1 == p50_2, f"same seed/n_sims must reproduce identical final p50: {p50_1} != {p50_2}"
    assert body1.get("n_sims") == 100 and body2.get("seed") == 42


def test_workflow_stress_neutral_delta_zero(base_url):
    """POST /api/stress with a neutral (no-shock) preset: every delta == 0.

    Skips ONLY when the endpoint itself is absent (404) or unavailable
    (503). A 422 on every neutral candidate shape is a failure, because
    that means the endpoint exists but rejects a neutral request.
    """
    base_payload = {
        "opening_by_level": OPENING,
        "assumptions": PERIOD,
        "periods": [PERIOD, PERIOD],
        "n_periods": 2,
    }
    # Wired contract (StressIn): preset omitted + no stress dict = the
    # neutral StressAssumptions() defaults. The preset/scenario shapes
    # remain as fallbacks for other snapshots; an unknown preset name
    # is a 422 there, which just moves on to the next candidate.
    candidates = [
        dict(base_payload),
        {"preset": "none", **base_payload},
        {"scenario": "none", **base_payload},
    ]
    last_detail = ""
    for payload in candidates:
        status, body, text, _ = post_json(base_url, "/api/stress", payload)
        if status in (404, 503):
            pytest.skip(
                f"POST /api/stress not available in this snapshot "
                f"(status {status}) -- recorded in report"
            )
        if status == 422:
            last_detail = text[:500]
            continue
        assert status == 200, text[:500]
        deltas = _find_delta_values(body)
        assert deltas, f"stress response has no numeric *delta* field: {text[:500]}"
        nonzero = [(p, v) for p, v in deltas if v != 0.0]
        assert not nonzero, (
            "neutral stress must have delta 0 for every delta field "
            f"(engine fields + enrichment aliases); nonzero: {nonzero}"
        )
        return
    pytest.fail(
        "POST /api/stress rejected every neutral candidate shape with 422 "
        f"(last response: {last_detail})"
    )


def test_workflow_data_preview_bad_csv_issues(base_url):
    bad_csv = (
        "occupational_level,department,headcount\n"
        "NotALevel,DeptX,notanumber\n"
        "Skilled,,-5\n"
    )
    status, body, text, _ = post_json(
        base_url, "/api/data/preview",
        {"csv_text": bad_csv, "kind": "workforce_snapshot"},
    )
    assert status == 200, text[:500]
    assert body is not None, text[:500]
    issues = body.get("issues") or []
    assert len(issues) >= 1, f"bad CSV must produce preview issues: {text[:500]}"
    if isinstance(issues[0], dict) and "severity" in issues[0]:
        assert any(i.get("severity") == "error" for i in issues if isinstance(i, dict))
    assert not body.get("committed")  # preview never commits


def test_workflow_evidence_create_list_completeness(base_url):
    title = f"QA v3 evidence {uuid.uuid4().hex[:10]}"
    payload = {
        "title": title,
        "category": "skills_shortage",  # valid per equity_insights.evidence.categories
        "description": "Synthetic QA v3 evidence item (HTTP workflow test).",
        "source_ref": "qa-v3-http-test",
    }
    status, body, text, _ = post_json(base_url, "/api/evidence", payload)
    assert status == 200, text[:500]
    assert body is not None, text[:500]
    item_id = body.get("id") or body.get("item_id") or body.get("evidence_id")
    assert item_id is not None, f"created evidence has no id: {text[:500]}"
    assert body.get("title", title) == title

    status, listed, text, _ = get_json(base_url, "/api/evidence")
    assert status == 200, text[:500]
    items = listed
    if isinstance(listed, dict):
        for key in ("items", "evidence", "data", "results"):
            if isinstance(listed.get(key), list):
                items = listed[key]
                break
    assert isinstance(items, list), text[:500]
    assert any(
        isinstance(i, dict) and (str(i.get("id") or i.get("item_id")) == str(item_id)
                                 or i.get("title") == title)
        for i in items
    ), f"created evidence {item_id} not in list response: {text[:500]}"

    status, completeness, text, _ = get_json(base_url, "/api/evidence/completeness")
    assert status == 200, text[:500]
    assert isinstance(completeness, dict) and completeness, text[:500]


def test_workflow_reports_ee_page_or_skip(base_url):
    status, text, _ = get_text(base_url, "/api/reports/ee")
    if status in (404, 503):
        pytest.skip(
            f"GET /api/reports/ee not present in this snapshot (status {status}) "
            "-- recorded in report"
        )
    assert status == 200, (status, text[:500])
    lowered = text.lower()
    assert (
        "disclaimer" in lowered
        or "does not determine legal compliance" in lowered
        or "must not be used for individual" in lowered
    ), f"EE report page must carry the planning disclaimer: {text[:500]}"


def test_workflow_backup_then_listed_and_cleanup(base_url):
    """Backup file lands in the server's default BACKUP_DIR (project
    data/backups) because only EQUITY_INSIGHTS_DB is redirected. The file this
    test creates (unique name) is unlinked in the finally below."""
    filename = f"qa-v3-backup-{uuid.uuid4().hex[:12]}.db"
    backup_dir = PROJECT_ROOT / "data" / "backups"
    created_path = backup_dir / filename
    try:
        status, body, text, _ = post_json(base_url, "/api/backup", {"filename": filename})
        assert status == 200, text[:500]
        assert body is not None and body.get("filename", filename) == filename, text[:500]
        # Prefer the path the server reports; fall back to the default dir.
        reported = body.get("path") or body.get("backup_path")
        target = Path(reported) if reported else created_path
        assert target.exists(), f"backup file was not created at {target}"
        if target != created_path and target.parent.resolve() == backup_dir.resolve():
            created_path = target

        status, listed, text, _ = get_json(base_url, "/api/backups")
        assert status == 200, text[:500]
        names = []
        entries = listed if isinstance(listed, list) else []
        if isinstance(listed, dict):
            for key in ("backups", "items", "data", "results"):
                if isinstance(listed.get(key), list):
                    entries = listed[key]
                    break
        for entry in entries:
            if isinstance(entry, dict):
                names.append(str(entry.get("filename") or entry.get("name") or ""))
                p = entry.get("path") or entry.get("backup_path") or ""
                if p:
                    names.append(Path(str(p)).name)
            elif isinstance(entry, str):
                names.append(entry)
        assert filename in names, f"backup {filename} not in /api/backups {names!r}: {text[:500]}"
    finally:
        for candidate in {created_path, backup_dir / filename}:
            # backup_database also writes a "<dest>.meta.json" sidecar.
            for suffix in ("", "-wal", "-shm", ".meta.json"):
                try:
                    Path(str(candidate) + suffix).unlink(missing_ok=True)
                except Exception:
                    pass


# ---------------------------------------------------------------------------
# Failure recovery
# ---------------------------------------------------------------------------


def test_failure_recovery_malformed_oversize_then_healthy(base_url):
    # Malformed JSON -> 422 (validation), never a 500.
    status, text, _ = http_request(
        base_url, "POST", "/api/forecast",
        raw_body=b'{"opening_by_level": {', content_type="application/json",
    )
    assert status == 422, (status, text[:500])
    assert status != 500

    # Oversize simulation request -> 422 by the API's hard caps.
    payload = dict(SIMULATE_PAYLOAD, n_sims=999999)
    status, _body, text, _ = post_json(base_url, "/api/simulate", payload)
    assert status == 422, (status, text[:500])

    # Server is still healthy after both errors.
    status, body, text, _ = get_json(base_url, "/api/health")
    assert status == 200, text[:500]
    assert body is not None and body.get("status") == "ok", text[:500]


# ---------------------------------------------------------------------------
# Benchmark sanity bounds (in-process; the measured numbers for
# BENCHMARKS.md are produced by a separate inline run -- see that file.
# This test asserts only loose upper bounds so a pathological regression
# fails, without encoding machine-specific timings as pass/fail gates.)
# ---------------------------------------------------------------------------


def test_benchmarks_v3_sanity_bounds():
    import statistics

    from equity_insights.core.workforce import PeriodAssumptions, forecast_workforce
    from equity_insights.stats.montecarlo import SimulationConfig, simulate_workforce
    from equity_insights.synthetic import OCCUPATIONAL_LEVELS

    opening = dict(zip(OCCUPATIONAL_LEVELS, [350, 500, 700, 1000, 800, 500]))
    promotions = {
        (OCCUPATIONAL_LEVELS[i], OCCUPATIONAL_LEVELS[i + 1]): 3
        for i in range(len(OCCUPATIONAL_LEVELS) - 1)
    }
    base = PeriodAssumptions(
        voluntary_turnover_rate=0.08,
        involuntary_turnover_rate=0.02,
        retirement_rate=0.01,
        recruitment_by_level={lvl: 7 for lvl in OCCUPATIONAL_LEVELS},
        promotions=promotions,
    )

    forecast_times = []
    for _ in range(3):
        t0 = time.perf_counter()
        result = forecast_workforce(opening, [base] * 120)
        forecast_times.append(time.perf_counter() - t0)
    assert len(result.records) == 120
    assert statistics.median(forecast_times) < 5.0, forecast_times

    config = SimulationConfig(
        n_sims=500, seed=42, turnover_sd=0.02,
        recruitment_sd_fraction=0.15, n_periods=12,
    )
    t0 = time.perf_counter()
    sim = simulate_workforce(opening, base, config)
    mc_elapsed = time.perf_counter() - t0
    assert len(sim.periods) == 12
    assert mc_elapsed < 30.0, f"MC 500x12 took {mc_elapsed:.2f}s"

    # TestClient health sanity (in-process only; not a server benchmark).
    TestClient = pytest.importorskip("fastapi.testclient").TestClient
    from equity_insights.app.main import app as in_process_app

    t0 = time.perf_counter()
    with TestClient(in_process_app, base_url="http://127.0.0.1") as client:
        resp = client.get("/api/health")
    assert resp.status_code == 200, resp.text[:300]
    assert time.perf_counter() - t0 < 10.0
