/* EquityLens dashboard logic — vanilla JS, no external libraries, works offline. */
(function () {
  "use strict";

  var COLORS = ["#0e7c7b", "#14304a", "#b7791f", "#7a4a9e", "#b3261e", "#2e7d32", "#455a8a", "#0aa3a2"];
  var state = { demo: null, forecast: null, methodology: {} };

  // ------------------------------------------------------------ utilities
  function $(id) { return document.getElementById(id); }
  function fmt(n) {
    if (n === null || n === undefined || n === "") return "—";
    var x = Number(n);
    if (isNaN(x)) return "—";
    return x.toLocaleString(undefined, { maximumFractionDigits: 2 });
  }
  function setStatus(id, msg, isError) {
    var el = $(id);
    if (!el) return;
    el.textContent = msg || "";
    el.className = "status-line" + (isError ? " error" : "");
  }
  function esc(s) {
    return String(s === null || s === undefined ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }
  function tableHtml(headers, rows) {
    var h = "<table><thead><tr>" + headers.map(function (x) { return "<th>" + esc(x) + "</th>"; }).join("") + "</tr></thead><tbody>";
    rows.forEach(function (r) {
      h += "<tr>" + r.map(function (c) { return "<td>" + esc(c) + "</td>"; }).join("") + "</tr>";
    });
    return h + "</tbody></table>";
  }

  function api(path, options) {
    return fetch(path, options).then(function (resp) {
      return resp.text().then(function (text) {
        var data = null;
        try { data = text ? JSON.parse(text) : null; } catch (e) { data = text; }
        if (!resp.ok) {
          var detail = (data && data.detail) ? data.detail : ("HTTP " + resp.status);
          var err = new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
          err.status = resp.status;
          throw err;
        }
        return data;
      });
    });
  }
  function postJson(path, body) {
    return api(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    });
  }

  // ------------------------------------------------------------ charts (canvas, no deps)
  function drawLineChart(canvasId, series, band) {
    var canvas = $(canvasId);
    if (!canvas || !canvas.getContext) return;
    var ctx = canvas.getContext("2d");
    var W = canvas.width, H = canvas.height;
    ctx.clearRect(0, 0, W, H);
    var padL = 52, padR = 14, padT = 30, padB = 26;
    var plotW = W - padL - padR, plotH = H - padT - padB;
    if (plotW <= 0 || plotH <= 0) return;

    var values = [];
    series.forEach(function (s) { (s.data || []).forEach(function (v) { if (isFinite(v)) values.push(Number(v)); }); });
    if (band) { band.lower.forEach(function (v) { values.push(Number(v)); }); band.upper.forEach(function (v) { values.push(Number(v)); }); }
    if (!values.length) {
      ctx.fillStyle = "#63707d"; ctx.font = "13px sans-serif";
      ctx.fillText("No data to chart yet.", padL, padT + 20);
      return;
    }
    var min = Math.min.apply(null, values), max = Math.max.apply(null, values);
    if (min === max) { min -= 1; max += 1; }
    var pad = (max - min) * 0.08; min -= pad; max += pad;

    function xAt(i, n) { return n <= 1 ? padL + plotW / 2 : padL + (i / (n - 1)) * plotW; }
    function yAt(v) { return padT + plotH - ((Number(v) - min) / (max - min)) * plotH; }

    // grid + y labels
    ctx.font = "11px sans-serif"; ctx.strokeStyle = "#d8e0e7"; ctx.fillStyle = "#63707d";
    for (var g = 0; g <= 4; g++) {
      var val = min + (max - min) * (g / 4);
      var y = yAt(val);
      ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(padL + plotW, y); ctx.stroke();
      ctx.fillText(fmt(Math.round(val * 10) / 10), 6, y + 4);
    }
    // band
    if (band && band.lower.length && band.upper.length) {
      ctx.beginPath();
      band.upper.forEach(function (v, i) { var x = xAt(i, band.upper.length), y = yAt(v); if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y); });
      for (var j = band.lower.length - 1; j >= 0; j--) ctx.lineTo(xAt(j, band.lower.length), yAt(band.lower[j]));
      ctx.closePath();
      ctx.fillStyle = "rgba(14,124,123,0.16)"; ctx.fill();
    }
    // series
    series.forEach(function (s, idx) {
      ctx.strokeStyle = s.color || COLORS[idx % COLORS.length];
      ctx.lineWidth = 2; ctx.beginPath();
      (s.data || []).forEach(function (v, i) {
        var x = xAt(i, (s.data || []).length), y = yAt(v);
        if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      });
      ctx.stroke();
      ctx.fillStyle = s.color || COLORS[idx % COLORS.length];
      (s.data || []).forEach(function (v, i) {
        ctx.beginPath(); ctx.arc(xAt(i, s.data.length), yAt(v), 2.6, 0, Math.PI * 2); ctx.fill();
      });
      // legend
      var lx = padL + idx * 150;
      ctx.fillStyle = s.color || COLORS[idx % COLORS.length];
      ctx.fillRect(lx, 8, 14, 4);
      ctx.fillStyle = "#1c2733";
      ctx.fillText(String(s.label || ("Series " + (idx + 1))).slice(0, 22), lx + 19, 14);
    });
    if (band) {
      var bx = padL + series.length * 150;
      ctx.fillStyle = "rgba(14,124,123,0.45)"; ctx.fillRect(bx, 8, 14, 6);
      ctx.fillStyle = "#1c2733"; ctx.fillText("P5 / P50 / P95 band", bx + 19, 14);
    }
    ctx.fillStyle = "#63707d";
    ctx.fillText("period →", padL + plotW - 52, H - 6);
  }

  function drawBarChart(canvasId, entries) {
    var canvas = $(canvasId);
    if (!canvas || !canvas.getContext) return;
    var ctx = canvas.getContext("2d");
    var W = canvas.width, H = canvas.height;
    ctx.clearRect(0, 0, W, H);
    if (!entries.length) {
      ctx.fillStyle = "#63707d"; ctx.font = "13px sans-serif";
      ctx.fillText("No data to chart yet.", 16, 28);
      return;
    }
    var padL = 44, padB = 42, padT = 16;
    var plotW = W - padL - 12, plotH = H - padT - padB;
    var max = Math.max.apply(null, entries.map(function (e) { return Number(e.value) || 0; }));
    if (max <= 0) max = 1;
    var slot = plotW / entries.length;
    ctx.font = "11px sans-serif";
    entries.forEach(function (e, i) {
      var bw = Math.min(slot * 0.62, 72);
      var bh = (Number(e.value) / max) * plotH;
      var x = padL + i * slot + (slot - bw) / 2;
      var y = padT + plotH - bh;
      ctx.fillStyle = COLORS[i % COLORS.length];
      ctx.fillRect(x, y, bw, bh);
      ctx.fillStyle = "#1c2733";
      ctx.fillText(fmt(e.value), x, y - 4);
      ctx.fillStyle = "#63707d";
      var label = String(e.label);
      if (label.length > 14) label = label.slice(0, 13) + "…";
      ctx.fillText(label, x, H - 18);
    });
    ctx.strokeStyle = "#d8e0e7";
    ctx.beginPath(); ctx.moveTo(padL, padT + plotH); ctx.lineTo(padL + plotW, padT + plotH); ctx.stroke();
  }

  // ------------------------------------------------------------ demo shaping
  function numOr(v, d) { var x = Number(v); return isNaN(x) ? d : x; }

  function normalizePromotions(raw) {
    if (!raw) return [];
    if (Array.isArray(raw)) {
      return raw.map(function (p) {
        return {
          from_level: String(p.from_level || p.from || ""),
          to_level: String(p.to_level || p.to || ""),
          count: numOr(p.count, 0)
        };
      }).filter(function (p) { return p.from_level && p.to_level; });
    }
    if (typeof raw === "object") {
      return Object.keys(raw).map(function (k) {
        var parts = k.split("->");
        if (parts.length !== 2) return null;
        return { from_level: parts[0], to_level: parts[1], count: numOr(raw[k], 0) };
      }).filter(Boolean);
    }
    return [];
  }

  function normalizePeriod(raw, demo) {
    raw = raw || {};
    var assumptions = (demo && demo.assumptions && !Array.isArray(demo.assumptions)) ? demo.assumptions : {};
    function pick() {
      for (var i = 0; i < arguments.length; i++) {
        if (arguments[i] !== undefined && arguments[i] !== null) return arguments[i];
      }
      return undefined;
    }
    return {
      voluntary_turnover_rate: numOr(pick(raw.voluntary_turnover_rate, assumptions.voluntary_turnover_rate), 0.02),
      involuntary_turnover_rate: numOr(pick(raw.involuntary_turnover_rate, assumptions.involuntary_turnover_rate), 0.005),
      retirement_rate: numOr(pick(raw.retirement_rate, assumptions.retirement_rate), 0),
      recruitment_by_level: raw.recruitment_by_level || raw.recruitment || demo.base_recruitment_by_level || {},
      promotions: normalizePromotions(raw.promotions)
    };
  }

  function demoPeriods(demo) {
    if (!demo) return [];
    var list = demo.periods || demo.forecast_periods || demo.base_periods;
    if (Array.isArray(list) && list.length) return list.map(function (p) { return normalizePeriod(p, demo); });
    if (Array.isArray(demo.assumptions) && demo.assumptions.length) {
      return demo.assumptions.map(function (p) { return normalizePeriod(p, demo); });
    }
    var single = normalizePeriod(demo.assumptions || {}, demo);
    return [single];
  }

  function demoOpening(demo) {
    if (!demo) return {};
    return demo.opening_by_level || demo.opening || {};
  }
  function demoBaseRecruitment(demo) {
    if (!demo) return {};
    if (demo.base_recruitment_by_level) return demo.base_recruitment_by_level;
    var periods = demoPeriods(demo);
    return (periods[0] && periods[0].recruitment_by_level) || {};
  }
  function demoSalary(demo) {
    if (!demo) return {};
    if (demo.salary_by_level) return demo.salary_by_level;
    if (demo.financial_assumptions && demo.financial_assumptions.salary_by_level) return demo.financial_assumptions.salary_by_level;
    if (demo.assumptions && demo.assumptions.salary_by_level) return demo.assumptions.salary_by_level;
    return {};
  }
  function buildFinancialAssumptions(demo) {
    var fa = (demo && demo.financial_assumptions) || {};
    return {
      salary_by_level: demoSalary(demo),
      recruitment_cost_per_hire: numOr($("fin-recruit-cost") && $("fin-recruit-cost").value, numOr(fa.recruitment_cost_per_hire, 15000)),
      onboarding_cost_per_hire: numOr($("fin-onboard-cost") && $("fin-onboard-cost").value, numOr(fa.onboarding_cost_per_hire, 5000)),
      training_cost_per_employee: numOr($("fin-training-cost") && $("fin-training-cost").value, numOr(fa.training_cost_per_employee, 2000)),
      replacement_cost_per_exit: numOr($("fin-replacement-cost") && $("fin-replacement-cost").value, numOr(fa.replacement_cost_per_exit, 25000)),
      inflation_rate_per_period: numOr($("fin-inflation") && $("fin-inflation").value, numOr(fa.inflation_rate_per_period, 0.005)),
      currency: fa.currency || "ZAR"
    };
  }
  function requireDemo() {
    if (!state.demo) throw new Error("Synthetic demonstration dataset not loaded yet — please wait or reload.");
    return state.demo;
  }

  // ------------------------------------------------------------ overview
  function loadHealth() {
    return api("/api/health").then(function (h) {
      var badge = $("health-badge");
      badge.textContent = "● " + (h.status || "ok") + " · v" + (h.version || "");
      badge.className = "badge badge-ok";
    }).catch(function (e) {
      var badge = $("health-badge");
      badge.textContent = "● unavailable";
      badge.className = "badge badge-err";
      setStatus("overview-status", "Health check failed: " + e.message, true);
    });
  }

  function loadOverviewForecast() {
    var demo = requireDemo();
    var periods = demoPeriods(demo).slice(0, 36);
    return postJson("/api/forecast", { opening_by_level: demoOpening(demo), periods: periods })
      .then(function (res) {
        state.forecast = res;
        $("kpi-closing").textContent = fmt(res.closing_total);
        $("kpi-reconciled").textContent = res.reconciled ? "Yes ✓" : "No ✗";
        var series = [Object.values(demoOpening(demo)).reduce(function (a, b) { return a + numOr(b, 0); }, 0)];
        (res.records || []).forEach(function (r) { series.push(numOr(r.closing_total, 0)); });
        drawLineChart("chart-overview", [{ label: "Closing headcount", data: series }], null);
        var entries = Object.keys(res.closing_by_level || {}).map(function (k) {
          return { label: k, value: res.closing_by_level[k] };
        });
        drawBarChart("chart-levels", entries);
        setStatus("overview-status", "Forecast reconciled: " + String(res.reconciled) + " · periods: " + (res.records || []).length);
      })
      .catch(function (e) {
        setStatus("overview-status", "Forecast unavailable: " + e.message, true);
        $("kpi-closing").textContent = "—";
        $("kpi-reconciled").textContent = "—";
      });
  }

  function loadDemo() {
    return api("/api/synthetic/hospitality").then(function (demo) {
      state.demo = demo;
      $("kpi-dataset").textContent = demo.label || demo.name || "hospitality";
      var opening = demoOpening(demo);
      $("kpi-opening").textContent = fmt(Object.values(opening).reduce(function (a, b) { return a + numOr(b, 0); }, 0));
      var summary = {
        label: demo.label || demo.name || "hospitality",
        opening_by_level: opening,
        levels: Object.keys(opening),
        base_recruitment_by_level: demo.base_recruitment_by_level || null,
        periods_available: demoPeriods(demo).length
      };
      $("dataset-summary").textContent = JSON.stringify(summary, null, 2);
      return loadOverviewForecast();
    }).catch(function (e) {
      setStatus("overview-status", "Could not load synthetic demonstration: " + e.message, true);
      setStatus("data-status", "Dataset load failed: " + e.message, true);
    });
  }

  // ------------------------------------------------------------ executive summary strip
  function findNumberByKeys(obj, keys, depth) {
    if (!obj || depth > 4) return null;
    if (typeof obj === "object") {
      for (var i = 0; i < keys.length; i++) {
        var v = obj[keys[i]];
        if (typeof v === "number" && isFinite(v)) return v;
      }
      var ks = Object.keys(obj);
      for (var j = 0; j < ks.length; j++) {
        var found = findNumberByKeys(obj[ks[j]], keys, depth + 1);
        if (found !== null) return found;
      }
    }
    return null;
  }
  function loadExecutiveSummary() {
    setStatus("executive-summary-status", "Loading executive summary…");
    var healthP = api("/api/health").then(function (h) {
      var el = $("exec-summary-health");
      if (el) el.textContent = (h.status || "ok") + " · v" + (h.version || "");
    }).catch(function (e) {
      var el = $("exec-summary-health");
      if (el) el.textContent = "unavailable";
      setStatus("executive-summary-status", "Health unavailable: " + e.message, true);
    });
    var dbP = api("/api/db/status").then(function (db) {
      var el = $("exec-summary-db");
      if (!el) return;
      var schema = db.schema_version !== undefined ? db.schema_version : db.version;
      var exists = db.exists !== undefined ? (db.exists ? "exists" : "missing") : "?";
      el.textContent = exists + " · schema " + (schema !== undefined && schema !== null ? schema : "—");
    }).catch(function (e) {
      var el = $("exec-summary-db");
      if (el) el.textContent = "unavailable";
    });
    var regP = api("/api/regulatory/active").then(function (res) {
      var active = res && res.active !== undefined ? res.active : res;
      renderRegulatoryIndicator(active ? active : null);
    }).catch(function (e) {
      var el = $("exec-summary-regulatory");
      if (el) el.textContent = "unavailable";
      var warnEl = $("exec-summary-reg-warning");
      if (warnEl) { warnEl.hidden = false; warnEl.textContent = "Warning: regulatory status unavailable (" + e.message + ")."; }
    });
    var evP = api("/api/evidence/completeness").then(function (ev) {
      var el = $("exec-summary-evidence");
      if (!el) return;
      var ratio = findNumberByKeys(ev, ["completeness_score", "completeness_ratio", "percent_complete", "completeness_percent", "complete_ratio", "ratio", "completeness"], 0);
      if (ratio !== null) {
        var pct = ratio <= 1 ? Math.round(ratio * 1000) / 10 : Math.round(ratio * 10) / 10;
        el.textContent = pct + "% complete";
      } else {
        var count = findNumberByKeys(ev, ["total", "total_items", "n_items", "items_count", "count"], 0);
        el.textContent = count !== null ? count + " item(s) tracked" : "loaded";
      }
    }).catch(function (e) {
      var el = $("exec-summary-evidence");
      if (el) el.textContent = "unavailable";
    });
    return Promise.all([healthP, dbP, regP, evP]).then(function () {
      setStatus("executive-summary-status", "Executive summary loaded.");
    });
  }

  // ------------------------------------------------------------ scenarios compare
  function runCompare() {
    var demo = requireDemo();
    var names = $("compare-names").value.split(",").map(function (s) { return s.trim(); }).filter(Boolean);
    var nPeriods = Math.max(1, Math.min(120, parseInt($("compare-periods").value, 10) || 12));
    setStatus("compare-status", "Running comparison…");
    return postJson("/api/scenarios/compare", {
      opening_by_level: demoOpening(demo),
      base_recruitment_by_level: demoBaseRecruitment(demo),
      scenario_names: names,
      n_periods: nPeriods
    }).then(function (res) {
      var scenarios = res.scenarios || {};
      var series = Object.keys(scenarios).map(function (name, i) {
        return { label: name, data: scenarios[name].closing_series || [], color: COLORS[i % COLORS.length] };
      });
      drawLineChart("chart-compare", series, null);
      var rows = Object.keys(scenarios).map(function (name) {
        var s = scenarios[name];
        return [name, fmt(s.final_total), fmt(s.deviation_from_baseline_final)];
      });
      $("compare-table").innerHTML = tableHtml(["Scenario", "Final total", "Deviation from baseline (final)"], rows);
      setStatus("compare-status", "Baseline: " + res.baseline);
    }).catch(function (e) {
      setStatus("compare-status", "Comparison failed: " + e.message, true);
    });
  }

  // ------------------------------------------------------------ feasibility
  function optionalNumber(id) {
    var el = $(id);
    if (!el || el.value === "" || el.value === null) return null;
    var x = Number(el.value);
    return isNaN(x) ? null : x;
  }
  function runFeasibility() {
    var demo = requireDemo();
    var constraints = {
      max_recruitment_per_period: optionalNumber("feas-max-recruit"),
      max_promotions_per_period: optionalNumber("feas-max-promo"),
      max_budget_per_period: optionalNumber("feas-max-budget"),
      min_total_headcount: optionalNumber("feas-min-total"),
      max_total_headcount: optionalNumber("feas-max-total"),
      training_capacity_per_period: optionalNumber("feas-training-cap")
    };
    Object.keys(constraints).forEach(function (k) { if (constraints[k] === null) delete constraints[k]; });
    setStatus("feasibility-status", "Assessing…");
    return postJson("/api/feasibility", {
      opening_by_level: demoOpening(demo),
      periods: demoPeriods(demo).slice(0, 12),
      constraints: constraints,
      financial_assumptions: buildFinancialAssumptions(demo)
    }).then(function (res) {
      var pillClass = res.status === "feasible" ? "" : (res.status === "infeasible" ? "bad" : "warn");
      $("feasibility-result").innerHTML =
        "<p><span class=\"pill pill-" + pillClass + "\">" + esc(res.status || "unknown") + "</span></p>" +
        "<h3>Binding constraints</h3><pre class=\"output-box\">" + esc(JSON.stringify(res.binding_constraints || [], null, 2)) + "</pre>" +
        "<h3>Explanations</h3><pre class=\"output-box\">" + esc(JSON.stringify(res.explanations || [], null, 2)) + "</pre>" +
        "<h3>Checks</h3><pre class=\"output-box\">" + esc(JSON.stringify(res.checks || {}, null, 2)) + "</pre>";
      setStatus("feasibility-status", "Status: " + (res.status || "unknown"));
    }).catch(function (e) {
      setStatus("feasibility-status", "Feasibility failed: " + e.message, true);
    });
  }

  // ------------------------------------------------------------ monte carlo
  function runSimulate() {
    var demo = requireDemo();
    var periods = demoPeriods(demo);
    var inputs = [$("sim-n"), $("sim-seed"), $("sim-periods")];
    if (!inputs.every(function (el) { return el.checkValidity() && Number.isSafeInteger(el.valueAsNumber); })) {
      setStatus("simulate-status", "Enter whole simulation counts, seed and periods within the displayed limits.", true);
      return;
    }
    var body = {
      opening_by_level: demoOpening(demo),
      assumptions: periods[0] || normalizePeriod({}, demo),
      n_sims: inputs[0].valueAsNumber,
      seed: inputs[1].valueAsNumber,
      n_periods: inputs[2].valueAsNumber
    };
    var target = $("sim-target");
    if (!target.checkValidity() || (target.value && !Number.isSafeInteger(target.valueAsNumber))) {
      setStatus("simulate-status", "Enter a non-negative whole target or leave it blank.", true);
      return;
    }
    if (target.value) body.target_total = target.valueAsNumber;
    var shockText = ($("sim-shock-json") && $("sim-shock-json").value || "").trim();
    if (shockText) {
      var shockParsed;
      try { shockParsed = JSON.parse(shockText); }
      catch (e) { setStatus("simulate-status", "Shock JSON is invalid: " + e.message, true); return; }
      if (!shockParsed || typeof shockParsed !== "object" || Array.isArray(shockParsed)) {
        setStatus("simulate-status", "Shock JSON must be an object.", true); return;
      }
      body.shock = shockParsed;
    }
    setStatus("simulate-status", "Simulating…");
    return postJson("/api/simulate", body).then(function (res) {
      var ps = res.periods || [];
      function pick(p, keys) {
        for (var i = 0; i < keys.length; i++) if (p[keys[i]] !== undefined && p[keys[i]] !== null) return Number(p[keys[i]]);
        return null;
      }
      var p5 = ps.map(function (p) { return pick(p, ["closing_total_p5", "p5"]); });
      var p50 = ps.map(function (p) { return pick(p, ["closing_total_p50", "p50"]); });
      var p95 = ps.map(function (p) { return pick(p, ["closing_total_p95", "p95"]); });
      drawLineChart("chart-simulate", [
        { label: "P50 (deterministic)", data: ps.map(function (p, i) { return p50[i]; }), color: "#14304a" }
      ], { lower: p5, upper: p95 });
      var prob = (res.probability_at_least_target === null || res.probability_at_least_target === undefined)
        ? "n/a (no target set)" : fmt(Math.round(Number(res.probability_at_least_target) * 1000) / 10) + "%";
      var rows = ps.map(function (p, i) {
        return [String(i + 1), fmt(p5[i]), fmt(p50[i]), fmt(p95[i]), fmt(p.mean), fmt(p.std)];
      });
      $("simulate-result").innerHTML =
        "<p>Deterministic closing total: <strong>" + fmt(res.deterministic_closing_total) + "</strong> · " +
        "Probability at least target: <strong>" + esc(prob) + "</strong> · n_sims: " + fmt(res.n_sims) + " · seed: " + fmt(res.seed) + "</p>" +
        tableHtml(["Period", "P5", "P50", "P95", "Mean", "Std"], rows);
      setStatus("simulate-status", "Simulation complete (seed " + res.seed + ").");
    }).catch(function (e) {
      setStatus("simulate-status", "Simulation failed: " + e.message, true);
    });
  }

  // ------------------------------------------------------------ stress testing
  function loadStressPresets() {
    return api("/api/stress/presets").then(function (res) {
      var names = [];
      if (Array.isArray(res)) names = res.map(function (x) { return typeof x === "string" ? x : String((x && (x.name || x.id)) || ""); }).filter(Boolean);
      else if (res && typeof res === "object") {
        if (Array.isArray(res.presets)) names = res.presets.map(function (x) { return typeof x === "string" ? x : String((x && (x.name || x.id)) || ""); }).filter(Boolean);
        else if (res.details && typeof res.details === "object") names = Object.keys(res.details);
        else if (Array.isArray(res.names)) names = res.names;
      }
      var sel = $("stress-preset");
      if (sel && names.length) {
        var current = sel.value;
        sel.innerHTML = '<option value="">Custom / none</option>' + names.map(function (n) {
          return '<option value="' + esc(n) + '">' + esc(n) + "</option>";
        }).join("");
        if (names.indexOf(current) >= 0) sel.value = current;
      }
      setStatus("stress-status", names.length ? "Stress presets loaded: " + names.join(", ") : "No stress presets returned by the server.");
    }).catch(function (e) {
      setStatus("stress-status", "Stress presets unavailable (" + e.message + "); manual preset names/JSON can still be used.");
    });
  }
  function runStress() {
    var demo;
    try { demo = requireDemo(); } catch (e) { setStatus("stress-status", e.message, true); return; }
    var stress = {};
    var numericFields = [
      ["stress-turnover-multiplier", "turnover_multiplier"],
      ["stress-recruitment-cost-multiplier", "recruitment_cost_multiplier"],
      ["stress-replacement-cost-multiplier", "replacement_cost_multiplier"],
      ["stress-inflation-shock", "inflation_shock"],
      ["stress-wage-escalation-shock", "wage_escalation_shock"],
      ["stress-budget-reduction-fraction", "budget_reduction_fraction"]
    ];
    numericFields.forEach(function (pair) {
      var val = optionalNumber(pair[0]);
      if (val !== null) stress[pair[1]] = val;
    });
    var freezeEl = $("stress-hiring-freeze");
    if (freezeEl && freezeEl.checked) stress.hiring_freeze = true;
    var jsonText = ($("stress-json") && $("stress-json").value || "").trim();
    if (jsonText) {
      var parsed;
      try { parsed = JSON.parse(jsonText); }
      catch (e) { setStatus("stress-status", "Stress JSON is invalid: " + e.message, true); return; }
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        setStatus("stress-status", "Stress JSON must be an object.", true); return;
      }
      Object.keys(parsed).forEach(function (k) { stress[k] = parsed[k]; });
    }
    var body = {
      opening_by_level: demoOpening(demo),
      periods: demoPeriods(demo).slice(0, 12),
      financial_assumptions: buildFinancialAssumptions(demo)
    };
    var preset = $("stress-preset") && $("stress-preset").value;
    if (preset) body.preset = preset;
    if (Object.keys(stress).length || !preset) body.stress = stress;
    setStatus("stress-status", "Running stress test…");
    var resultEl = $("stress-result");
    if (resultEl) resultEl.innerHTML = "<p class=\"muted\">Running stress test…</p>";
    return postJson("/api/stress", body).then(function (res) {
      renderStressResult(res || {});
      setStatus("stress-status", "Stress test complete.");
    }).catch(function (e) {
      if (resultEl) resultEl.innerHTML = "<p class=\"muted\">Stress test failed — see status below.</p>";
      setStatus("stress-status", "Stress test failed: " + e.message, true);
    });
  }
  function renderStressResult(res) {
    var baseline = res.baseline_series, stressed = res.stressed_series;
    var resultEl = $("stress-result");
    if (!resultEl) return;
    var html = "";
    var deltaTotal = res.delta_total;
    var bTot = res.baseline_closing_total;
    var sTot = res.stressed_closing_total;
    if (bTot !== null || sTot !== null) {
      html += "<p>Baseline final: <strong>" + fmt(bTot) + "</strong> · Stressed final: <strong>" + fmt(sTot) + "</strong> · Headcount change: <strong>" + fmt(deltaTotal) + "</strong></p>";
    }
    if (baseline.length || stressed.length) {
      drawLineChart("chart-stress", [
        { label: "Baseline", data: baseline, color: "#14304a" },
        { label: "Stressed", data: stressed, color: "#b3261e" }
      ], null);
      var n = Math.max(baseline.length, stressed.length);
      var reach = function (arr, i) { return i < arr.length ? arr[i] : (arr.length ? arr[arr.length - 1] : null); };
      var rows = [];
      for (var i = 0; i < n; i++) {
        var b = reach(baseline, i), s = reach(stressed, i);
        rows.push([String(i + 1), fmt(b), fmt(s), (b !== null && s !== null) ? fmt(s - b) : "—"]);
      }
      html += "<p class=\"chart-legend\"><span class=\"legend-swatch legend-median\" aria-hidden=\"true\"></span> Baseline · <span class=\"legend-swatch legend-p95\" aria-hidden=\"true\"></span> Stressed</p>";
      html += tableHtml(["Period", "Baseline closing", "Stressed closing", "Delta"], rows);
    } else {
      drawLineChart("chart-stress", [], null);
      html += "<p class=\"muted\">No baseline/stressed series were returned; raw response below.</p>";
    }
    html += "<pre class=\"output-box\">" + esc(JSON.stringify(res, null, 2)) + "</pre>";
    resultEl.innerHTML = html;
  }

  // ------------------------------------------------------------ financials
  function percent(rate) {
    return rate == null ? "Unavailable" : fmt(100 * rate) + "%";
  }

  async function runAnalysis(id, path, payload, render) {
    var output = $(id + "-result");
    output.textContent = "";
    setStatus(id + "-status", "Running…");
    try {
      var input = JSON.parse($(id + "-input").value);
      var result = await postJson(path, payload(input));
      output.innerHTML = render(result);
      setStatus(id + "-status", result.valid === false ? "Validation failed" : "Complete", result.valid === false);
    } catch (e) {
      setStatus(id + "-status", e.message, true);
    }
  }

  function runBacktest() {
    return runAnalysis("backtest", "/api/backtest", function (history) {
      var train = $("backtest-train"), horizon = $("backtest-horizon");
      if (!train.checkValidity() || !horizon.checkValidity()) throw new Error("Check the training length and horizon. Both must be positive whole numbers within range.");
      return { history: history, min_train: train.valueAsNumber, horizon: horizon.valueAsNumber };
    }, function (r) {
      var rows = r.rolling_origin.origins.map(function (o) {
        return [o.train_end, o.forecast.join(", "), o.actual.join(", ")];
      });
      return tableHtml(["Pairs", "MAE", "RMSE", "Bias", "MAPE"],
        [[r.n, fmt(r.mae), fmt(r.rmse), fmt(r.bias), percent(r.mape)]]) +
        "<p>" + esc(r.methodology) + " " + esc(r.prediction_interval_coverage.note) + "</p>" +
        tableHtml(["Training periods", "Forecast", "Observed"], rows) +
        "<details><summary>Data quality</summary><pre>" + esc(JSON.stringify(r.data_quality, null, 2)) + "</pre></details>";
    });
  }

  function runTurnover() {
    return runAnalysis("turnover", "/api/calibration/turnover-params", function (records) {
      return { records: records };
    }, function (r) {
      return "<p>" + fmt(r.n_periods) + " periods · Pooled opening " + fmt(r.opening_total) + "</p>" +
        tableHtml(["Voluntary", "Involuntary", "Retirement", "All exits", "Hires"],
          [[r.voluntary_rate, r.involuntary_rate, r.retirement_rate, r.total_exit_rate, r.hire_ratio].map(percent)]) +
        "<p>" + esc(r.methodology) + "</p><p>" + esc(r.warnings.join(", ").replace(/_/g, " ")) + "</p>";
    });
  }

  function validateInterop() {
    return runAnalysis("interop", "/api/interop/validate", function (payload) {
      return { payload: payload };
    }, function (r) {
      return r.valid ? "<p>Valid contract version " + esc(r.version) + "</p>" :
        tableHtml(["Contract errors"], r.errors.map(function (error) { return [error]; }));
    });
  }

  async function showContract(example) {
    try {
      var r = await api("/api/interop/contract");
      if (example) {
        $("interop-input").value = JSON.stringify(r.example, null, 2);
        $("interop-result").textContent = "";
        setStatus("interop-status", "Synthetic example loaded.");
      } else {
        $("interop-contract").textContent = JSON.stringify({
          versions: r.supported_versions, kinds: r.kinds, snapshot: r.snapshot_fields,
          movements: r.movements_fields, row: r.row_fields, scenario: r.scenario_fields
        }, null, 2);
      }
    } catch (e) { setStatus("interop-status", e.message, true); }
  }

  function runFinancials() {
    var demo = requireDemo();
    setStatus("financial-status", "Projecting…");
    return postJson("/api/financials", {
      opening_by_level: demoOpening(demo),
      periods: demoPeriods(demo).slice(0, 12),
      financial_assumptions: buildFinancialAssumptions(demo)
    }).then(function (res) {
      var rows = (res.periods || []).map(function (p, i) {
        return [String(i + 1), fmt(p.remuneration), fmt(p.recruitment_cost), fmt(p.onboarding_cost),
                fmt(p.training_cost), fmt(p.replacement_cost), fmt(p.total)];
      });
      $("financial-result").innerHTML =
        "<p>Total cost: <strong>" + fmt(res.total_cost) + "</strong> " + esc(res.currency || "") +
        " · Closing total: " + fmt(res.closing_total) + "</p>" +
        tableHtml(["Period", "Remuneration", "Recruitment", "Onboarding", "Training", "Replacement", "Total"], rows);
      setStatus("financial-status", "Financial projection complete.");
    }).catch(function (e) {
      setStatus("financial-status", "Financial projection failed: " + e.message, true);
    });
  }

  // ------------------------------------------------------------ EE analysis
  function runEE() {
    $("ee-result").textContent = "";
    var threshold = $("ee-threshold");
    if (!threshold.checkValidity() || !Number.isInteger(threshold.valueAsNumber)) {
      setStatus("ee-status", "Enter a whole threshold from " + threshold.min + " to " + threshold.max + ".", true);
      return;
    }
    var parsed;
    try { parsed = JSON.parse($("ee-representation").value); }
    catch (e) { setStatus("ee-status", "Representation JSON is invalid: " + e.message, true); return; }
    setStatus("ee-status", "Analysing aggregate representation…");
    return postJson("/api/ee/analysis", {
      sector: $("ee-sector").value || "",
      as_of: $("ee-date").value || null,
      representation: parsed,
      small_group_threshold: threshold.valueAsNumber
    }).then(function (res) {
      var pkg = res.package;
      $("ee-disclaimer").textContent = [res.disclaimer, res.qualification, res.as_of,
        pkg && pkg.package_id, pkg && pkg.effective.basis, pkg && pkg.currency.reason].filter(Boolean).join(" · ");
      var rows = [];
      Object.keys(res.levels || {}).forEach(function (level) {
        var lvl = res.levels[level];
        Object.keys(lvl.groups || {}).forEach(function (group) {
          var g = lvl.groups[group];
          rows.push([level, group, g.workforce_share == null ? "Withheld" : fmt(100 * g.workforce_share),
                     g.target_percent !== undefined ? fmt(g.target_percent) : "—",
                     g.representation_gap !== undefined ? fmt(100 * g.representation_gap) : "—"]);
        });
      });
      $("ee-result").innerHTML =
        "<p>Status: <span class=\"pill\">" + esc(res.status || "") + "</span> · Suppressed groups: " +
        fmt(res.suppressed_count) + (res.reason ? " · " + esc(res.reason) : "") + "</p>" +
        (rows.length ? tableHtml(["Level", "Group", "Workforce %", "Target %", "Gap (percentage points)"], rows)
                     : "<p class=\"muted\">No disclosable groups.</p>");
      setStatus("ee-status", "Aggregate analysis complete. Suppressed values are never shown.");
    }).catch(function (e) {
      setStatus("ee-status", "EE analysis failed: " + e.message, true);
    });
  }

  // ------------------------------------------------------------ regulatory
  function packageIdOf(pkg) {
    if (!pkg || typeof pkg !== "object") return String(pkg || "");
    return pkg.package_id || pkg.id || pkg.name || "";
  }
  function renderPackages(list) {
    var pkgs = [];
    if (Array.isArray(list)) pkgs = list;
    else if (list && Array.isArray(list.packages)) pkgs = list.packages;
    else if (list && typeof list === "object") pkgs = [list];
    if (!pkgs.length) {
      $("reg-packages").innerHTML = "<p class=\"muted\">No regulatory packages available.</p>";
      return;
    }
    var html = "<table><thead><tr><th>Package</th><th>Title</th><th>Version</th><th>Status</th><th>Activation</th><th>Action</th></tr></thead><tbody>";
    pkgs.forEach(function (p) {
      var id = packageIdOf(p);
      var ready = (p.activation_ready === true) ? "ready" : "not ready";
      html += "<tr><td>" + esc(id || "—") + "</td><td>" + esc(p.title || p.label || "—") + "</td><td>" +
        esc(p.version || "—") + "</td><td>" + esc(p.status || "—") + "</td><td>" + esc(ready) + "</td><td>" +
        (id && p.activation_ready && p.kind !== "eap_reference" ? '<button type="button" data-activate="' + esc(id) + '">Activate</button>' : "") + "</td></tr>";
    });
    $("reg-packages").innerHTML = html + "</tbody></table>";
  }
  function regulatoryLabel(active) {
    if (!active) return "";
    var name = packageIdOf(active) || "active";
    var ver = active.version || active.schema_version || "";
    var title = active.title || active.label || "";
    return name + (title ? " — " + title : "") + (ver ? " (v" + ver + ")" : "");
  }
  function regulatoryTargetCount(active) {
    if (!active || typeof active !== "object") return null;
    var targets = active.targets || active.representation_targets || active.sectoral_targets;
    if (Array.isArray(targets)) return targets.length;
    if (targets && typeof targets === "object") return Object.keys(targets).length;
    return null;
  }
  function renderRegulatoryIndicator(active) {
    var indicator = $("reg-indicator");
    var execEl = $("exec-summary-regulatory");
    var warnEl = $("exec-summary-reg-warning");
    var noteEl = $("exec-summary-regulatory-note");
    if (active) {
      var label = regulatoryLabel(active);
      var count = regulatoryTargetCount(active);
      var detail = label || "active";
      if (count !== null) detail += " · " + count + " target entr" + (count === 1 ? "y" : "ies");
      if (indicator) indicator.innerHTML = '<span class="pill">Active: ' + esc(detail) + "</span>";
      if (execEl) execEl.textContent = detail;
      if (noteEl) noteEl.innerHTML = ' <span class="pill">activated</span>';
      if (warnEl) warnEl.hidden = true;
      if ($("kpi-regulatory")) $("kpi-regulatory").textContent = packageIdOf(active) || "active";
    } else {
      if (indicator) indicator.innerHTML = '<span class="pill pill-warn">Warning: no regulatory package activated</span>';
      if (execEl) execEl.textContent = "none activated";
      if (noteEl) noteEl.innerHTML = ' <span class="pill pill-warn">warning</span>';
      if (warnEl) warnEl.hidden = false;
      if ($("kpi-regulatory")) $("kpi-regulatory").textContent = "none";
    }
  }
  function options(values) {
    return values.map(function (value) { return "<option>" + esc(value) + "</option>"; }).join("");
  }

  async function loadEap() {
    try {
      var packages = await api("/api/regulatory/eap");
      if (!packages.length) throw new Error("No local EAP references available.");
      var select = $("eap-package"), region = $("eap-region");
      select.innerHTML = options(packages.map(function (p) { return p.package_id + " · " + p.status; }));
      function show() {
        var pkg = packages[select.selectedIndex];
        var rows = pkg.records.filter(function (r) { return r.geography === region.value; });
        $("eap-result").innerHTML = "<p>" + esc(pkg.title) + "</p>" +
          tableHtml(["Population group", "Gender", "Share", "Period", "Verification"], rows.map(function (r) {
            return [r.population_group, r.gender, r.percentage == null ? "Unavailable" : fmt(r.percentage) + "%",
              r.reference_period, r.verification_status];
          })) + "<details><summary>Denominators and sources</summary>" + rows.map(function (r) {
            return "<p>" + esc(r.population_group + " · " + r.gender + " — " + r.denominator) + "</p>";
          }).join("") + "</details>";
        setStatus("eap-status", "Review due " + (pkg.currency_review_due || "unknown") + " · " + pkg.applicable_basis);
      }
      function choose() {
        region.innerHTML = options(Array.from(new Set(packages[select.selectedIndex].records.map(function (r) { return r.geography; }))));
        show();
      }
      select.onchange = choose;
      region.onchange = show;
      choose();
    } catch (e) { setStatus("eap-status", e.message, true); }
  }

  function loadRegulatory() {
    var p1 = api("/api/regulatory/active").then(function (res) {
      var active = res && res.active !== undefined ? res.active : res;
      $("reg-active").textContent = JSON.stringify(active, null, 2);
      renderRegulatoryIndicator(active);
      var targets = (active && active.targets) || [];
      $("ee-sectors").innerHTML = options(Array.from(new Set(targets.map(function (t) { return t.sector; }))));
      $("ee-labels").innerHTML = tableHtml(["Level", "Group"], targets.filter(function (t) {
        return t.sector === targets[0].sector;
      }).map(function (t) { return [t.occupational_level, t.group]; }));
    }).catch(function (e) {
      $("reg-active").textContent = "Unavailable: " + e.message;
      $("kpi-regulatory").textContent = "—";
      var indicator = $("reg-indicator");
      if (indicator) indicator.innerHTML = '<span class="pill pill-warn">Regulatory status unavailable: ' + esc(e.message) + "</span>";
    });
    var p2 = api("/api/regulatory/packages").then(function (res) {
      renderPackages(res);
    }).catch(function (e) {
      $("reg-packages").innerHTML = "<p class=\"muted\">Packages unavailable: " + esc(e.message) + "</p>";
    });
    return Promise.all([p1, p2]);
  }
  function activatePackage(id) {
    setStatus("reg-status", "Activating " + id + "…");
    return postJson("/api/regulatory/" + encodeURIComponent(id) + "/activate", {})
      .then(function (res) {
        setStatus("reg-status", "Activated: " + JSON.stringify(res).slice(0, 300));
        return loadRegulatory();
      }).catch(function (e) {
        setStatus("reg-status", e.message, true);
        return loadRegulatory();
      });
  }
  function rollbackPackage() {
    setStatus("reg-status", "Rolling back…");
    return postJson("/api/regulatory/rollback", {})
      .then(function (res) {
        setStatus("reg-status", "Rolled back: " + JSON.stringify(res).slice(0, 300));
        return loadRegulatory();
      }).catch(function (e) {
        setStatus("reg-status", e.message, true);
        return loadRegulatory();
      });
  }

  // ------------------------------------------------------------ methodology
  function loadMethodologyList() {
    return api("/api/methodology").then(function (all) {
      state.methodology = all || {};
      var sel = $("methodology-select");
      sel.innerHTML = "";
      Object.keys(state.methodology).forEach(function (k) {
        var opt = document.createElement("option");
        opt.value = k; opt.textContent = k;
        sel.appendChild(opt);
      });
      if (Object.keys(state.methodology).length) loadMethodologyOne();
    }).catch(function (e) {
      setStatus("methodology-status", "Methodology unavailable: " + e.message, true);
    });
  }
  function loadMethodologyOne() {
    var metric = $("methodology-select").value;
    if (!metric) return;
    return api("/api/methodology/" + encodeURIComponent(metric)).then(function (m) {
      var fields = ["definition", "formula", "inputs", "denominator", "assumptions",
                    "methodology_version", "dataset_version", "limitations", "interpretation"];
      var rows = fields.map(function (f) { return [f, m[f] !== undefined ? m[f] : "—"]; });
      $("methodology-result").innerHTML = tableHtml(["Field", "Detail"], rows);
      setStatus("methodology-status", "Showing: " + metric);
    }).catch(function (e) {
      setStatus("methodology-status", "Methodology load failed: " + e.message, true);
    });
  }

  // ------------------------------------------------------------ data management
  function loadDatasetList() {
    return api("/api/synthetic").then(function (names) {
      var list = Array.isArray(names) ? names : ["hospitality"];
      if (!list.length) list = ["hospitality"];
      var sel = $("dataset-select");
      sel.innerHTML = "";
      list.forEach(function (n) {
        var opt = document.createElement("option");
        opt.value = n; opt.textContent = n;
        sel.appendChild(opt);
      });
    }).catch(function () {
      var sel = $("dataset-select");
      sel.innerHTML = '<option value="hospitality">hospitality</option>';
    });
  }
  function loadSelectedDataset() {
    var name = $("dataset-select").value || "hospitality";
    return api("/api/synthetic/" + encodeURIComponent(name)).then(function (data) {
      var opening = (data && (data.opening_by_level || data.opening)) || {};
      $("dataset-summary").textContent = JSON.stringify({
        dataset: name,
        label: data.label || data.name || name,
        opening_total: Object.values(opening).reduce(function (a, b) { return a + numOr(b, 0); }, 0),
        opening_by_level: opening
      }, null, 2);
      setStatus("data-status", "Loaded dataset: " + name);
    }).catch(function (e) {
      setStatus("data-status", "Dataset load failed: " + e.message, true);
    });
  }
  function loadScenarioList() {
    return api("/api/scenarios").then(function (list) {
      var rows = (list || []).map(function (s) { return [s.name, s.created_at || "—"]; });
      $("kpi-scenarios").textContent = fmt((list || []).length);
      if (!rows.length) {
        $("scenario-list").innerHTML = "<p class=\"muted\">No saved scenarios.</p>";
        return;
      }
      var html = "<table><thead><tr><th>Name</th><th>Created</th><th>Action</th></tr></thead><tbody>";
      (list || []).forEach(function (s) {
        html += "<tr><td>" + esc(s.name) + "</td><td>" + esc(s.created_at || "—") + "</td><td>" +
          '<button type="button" data-delete-scenario="' + esc(s.name) + '">Delete</button></td></tr>';
      });
      $("scenario-list").innerHTML = html + "</tbody></table>";
    }).catch(function (e) {
      setStatus("data-status", "Scenario list failed: " + e.message, true);
    });
  }
  function saveScenario() {
    var name = $("scenario-name").value.trim();
    if (!name) { setStatus("data-status", "Enter a scenario name first.", true); return; }
    var payload;
    try { payload = JSON.parse($("scenario-payload").value || "{}"); }
    catch (e) { setStatus("data-status", "Payload JSON invalid: " + e.message, true); return; }
    return postJson("/api/scenarios", { name: name, payload: payload }).then(function () {
      setStatus("data-status", "Saved scenario: " + name);
      return loadScenarioList();
    }).catch(function (e) {
      setStatus("data-status", "Save failed: " + e.message, true);
    });
  }
  function deleteScenario(name) {
    return api("/api/scenarios/" + encodeURIComponent(name), { method: "DELETE" }).then(function () {
      setStatus("data-status", "Deleted scenario: " + name);
      return loadScenarioList();
    }).catch(function (e) {
      setStatus("data-status", "Delete failed: " + e.message, true);
    });
  }

  // ------------------------------------------------------------ v0.2 import wizard
  function findMissingShare(obj, depth) {
    if (!obj || typeof obj !== "object" || depth > 5) return undefined;
    if (Object.prototype.hasOwnProperty.call(obj, "missing_share")) return obj.missing_share;
    if (Object.prototype.hasOwnProperty.call(obj, "missingShare")) return obj.missingShare;
    var keys = Object.keys(obj);
    for (var i = 0; i < keys.length; i++) {
      var found = findMissingShare(obj[keys[i]], depth + 1);
      if (found !== undefined) return found;
    }
    return undefined;
  }
  function formatMissingShare(ms) {
    if (typeof ms === "number" && isFinite(ms)) {
      var pct = ms <= 1 ? Math.round(ms * 1000) / 10 : Math.round(ms * 10) / 10;
      return pct + "% missing (missing_share=" + ms + ")";
    }
    if (ms && typeof ms === "object") {
      var parts = Object.keys(ms).map(function (k) { return k + ": " + String(ms[k]); });
      return parts.join(", ");
    }
    return String(ms);
  }
  function renderDataQualityWarning(data) {
    var el = $("import-quality-warning");
    if (!el) return;
    var ms = findMissingShare(data, 0);
    if (ms === undefined || ms === null) { el.innerHTML = ""; return; }
    var isZero = (typeof ms === "number" && ms === 0);
    var cls = isZero ? "alert" : "alert alert-warn";
    var role = isZero ? "status" : "alert";
    el.innerHTML = "<div class=\"" + cls + "\" role=\"" + role + "\">Data-quality warning: " +
      esc(formatMissingShare(ms)) + ". Review missing values before committing this import.</div>";
  }
  function renderImportIssues(data) {
    var issues = (data && data.issues) || [];
    var dups = (data && data.duplicates) || [];
    var html = "";
    if (issues.length) {
      var rows = issues.map(function (it) {
        if (typeof it === "object" && it !== null) {
          return [String(it.row !== undefined ? it.row : "—"),
                  String(it.column !== undefined ? it.column : "—"),
                  String(it.severity !== undefined ? it.severity : "error"),
                  String(it.message !== undefined ? it.message : JSON.stringify(it))];
        }
        return ["—", "—", "error", String(it)];
      });
      html += "<h3>Issues</h3>" + tableHtml(["Row", "Column", "Severity", "Message"], rows);
    } else {
      html += "<p class=\"muted\">No issues reported.</p>";
    }
    if (dups.length) {
      html += "<h3>Duplicates</h3><pre class=\"output-box\">" + esc(JSON.stringify(dups, null, 2)) + "</pre>";
    }
    return html;
  }
  function renderImportResult(data) {
    var html = "<p>Committed: <strong>" + esc(String(!!(data && data.committed))) + "</strong>" +
      (data && data.name ? " · Dataset: <strong>" + esc(data.name) + "</strong>" : "") + "</p>";
    var payload = data && data.payload;
    if (payload && typeof payload === "object") {
      var rowsList = payload.rows || payload.records;
      if (Array.isArray(rowsList) && rowsList.length && typeof rowsList[0] === "object") {
        var headers = Object.keys(rowsList[0]);
        var rows = rowsList.map(function (r) {
          return headers.map(function (h) { return r[h] === undefined ? "—" : String(r[h]); });
        });
        html += tableHtml(headers, rows);
      } else {
        html += "<h3>Preview payload</h3><pre class=\"output-box\">" + esc(JSON.stringify(payload, null, 2)) + "</pre>";
      }
    }
    $("import-result").innerHTML = html;
    $("import-issues").innerHTML = renderImportIssues(data);
    renderDataQualityWarning(data);
  }
  function runImportPreview() {
    var csvText = $("import-csv").value || "";
    if (!csvText.trim()) { setStatus("import-status", "Paste CSV text or choose a file first.", true); return; }
    setStatus("import-status", "Previewing import…");
    return postJson("/api/data/preview", { csv_text: csvText, kind: $("import-kind").value })
      .then(function (res) {
        renderImportResult(res || {});
        setStatus("import-status", res && res.committed ? "Preview committed (unexpected)." : "Preview complete — review issues, then commit.");
        loadDatasets();
      }).catch(function (e) { setStatus("import-status", "Preview failed: " + e.message, true); });
  }
  function runImportCommit() {
    var csvText = $("import-csv").value || "";
    var name = ($("import-name").value || "").trim();
    if (!csvText.trim()) { setStatus("import-status", "Paste CSV text or choose a file first.", true); return; }
    if (!name) { setStatus("import-status", "Enter a dataset name first.", true); return; }
    setStatus("import-status", "Committing import…");
    return postJson("/api/data/import", { csv_text: csvText, name: name, kind: $("import-kind").value, commit: true })
      .then(function (res) {
        renderImportResult(res || {});
        var committed = res && res.committed;
        setStatus("import-status", committed ? "Import committed: " + name : "Import not committed — see issues below.", !committed);
        return loadDatasets();
      }).catch(function (e) { setStatus("import-status", "Import failed: " + e.message, true); });
  }

  // ------------------------------------------------------------ v0.2 datasets
  function datasetNameOf(d) {
    return (d && typeof d === "object") ? String(d.name || d.dataset || d.id || "") : String(d || "");
  }
  function loadDatasets() {
    setStatus("datasets-status", "Loading datasets…");
    return api("/api/data/datasets").then(function (res) {
      var list = Array.isArray(res) ? res : ((res && (res.datasets || res.items)) || []);
      var selA = $("dataset-a-select"), selB = $("dataset-b-select");
      [selA, selB].forEach(function (sel) {
        if (!sel) return;
        sel.innerHTML = "";
        list.forEach(function (d) {
          var n = datasetNameOf(d);
          if (!n) return;
          var opt = document.createElement("option");
          opt.value = n; opt.textContent = n;
          sel.appendChild(opt);
        });
        if (!list.length) sel.innerHTML = '<option value="">(none)</option>';
      });
      if (selB && selB.options.length > 1) selB.selectedIndex = 1;
      if (!list.length) {
        $("datasets-list").innerHTML = "<p class=\"muted\">No imported datasets yet. Use the Import Wizard.</p>";
      } else {
        var rows = list.map(function (d) {
          return [datasetNameOf(d) || "—",
                  (d && typeof d === "object") ? String(d.kind || d.created_at || "—") : "dataset"];
        });
        $("datasets-list").innerHTML = tableHtml(["Dataset", "Kind / created"], rows);
      }
      setStatus("datasets-status", "Datasets: " + list.length);
    }).catch(function (e) {
      $("datasets-list").innerHTML = "<p class=\"muted\">Datasets unavailable: " + esc(e.message) + "</p>";
      setStatus("datasets-status", "Dataset list failed: " + e.message, true);
    });
  }
  function loadOneDataset() {
    var name = $("dataset-a-select") && $("dataset-a-select").value;
    if (!name) { setStatus("datasets-status", "Select a dataset first.", true); return; }
    setStatus("datasets-status", "Loading dataset…");
    return api("/api/data/datasets/" + encodeURIComponent(name)).then(function (res) {
      $("datasets-detail").textContent = JSON.stringify(res, null, 2);
      setStatus("datasets-status", "Loaded dataset: " + name);
    }).catch(function (e) { setStatus("datasets-status", "Load failed: " + e.message, true); });
  }
  function compareDatasets() {
    var a = $("dataset-a-select") && $("dataset-a-select").value;
    var b = $("dataset-b-select") && $("dataset-b-select").value;
    if (!a || !b) { setStatus("datasets-status", "Select two datasets to compare.", true); return; }
    setStatus("datasets-status", "Comparing…");
    return postJson("/api/data/compare", { name_a: a, name_b: b }).then(function (res) {
      $("datasets-compare-result").innerHTML =
        "<pre class=\"output-box\">" + esc(JSON.stringify(res, null, 2)) + "</pre>";
      setStatus("datasets-status", "Comparison complete: " + a + " vs " + b);
    }).catch(function (e) { setStatus("datasets-status", "Compare failed: " + e.message, true); });
  }

  // ------------------------------------------------------------ v0.2 succession
  function runSuccession() {
    var demo;
    try { demo = requireDemo(); } catch (e) { setStatus("succession-status", e.message, true); return; }
    var config = {
      promotion_readiness_rate: numOr($("succ-readiness").value, 0.6),
      training_cost_per_promotion: numOr($("succ-training-cost").value, 0)
    };
    var levelsText = ($("succ-levels").value || "").trim();
    if (levelsText) config.leadership_levels = levelsText.split(",").map(function (s) { return s.trim(); }).filter(Boolean);
    var body = { opening_by_level: demoOpening(demo), periods: demoPeriods(demo).slice(0, 12), config: config };
    if ($("succ-use-financial") && $("succ-use-financial").checked) body.financial_assumptions = buildFinancialAssumptions(demo);
    setStatus("succession-status", "Assessing succession…");
    return postJson("/api/succession", body).then(function (res) {
      res = res || {};
      var warnings = res.warnings || [];
      var levels = res.levels || res.by_level || {};
      var html = "";
      if (levels && typeof levels === "object" && !Array.isArray(levels) && Object.keys(levels).length) {
        var rows = Object.keys(levels).map(function (k) {
          var v = levels[k];
          return [k, (v && typeof v === "object") ? JSON.stringify(v) : String(v)];
        });
        html += tableHtml(["Level", "Assessment"], rows);
      } else if (Array.isArray(levels) && levels.length) {
        html += tableHtml(["Level", "Assessment"], levels.map(function (v, i) { return [String(i + 1), JSON.stringify(v)]; }));
      } else {
        html += "<p class=\"muted\">No level detail returned.</p>";
      }
      if (warnings.length) {
        html += "<h3>Warnings</h3><ul>" + warnings.map(function (w) {
          return "<li>" + esc(typeof w === "object" ? JSON.stringify(w) : String(w)) + "</li>";
        }).join("") + "</ul>";
      } else {
        html += "<p class=\"muted\">No warnings returned.</p>";
      }
      html += "<pre class=\"output-box\">" + esc(JSON.stringify(res, null, 2)) + "</pre>";
      $("succession-result").innerHTML = html;
      setStatus("succession-status", "Succession assessment complete.");
    }).catch(function (e) { setStatus("succession-status", "Succession failed: " + e.message, true); });
  }

  // ------------------------------------------------------------ v0.2 evidence
  function evidenceIdOf(item) { return item && (item.id !== undefined ? item.id : item.item_id); }
  function loadEvidence() {
    var params = new URLSearchParams();
    var st = $("ev-filter-status") && $("ev-filter-status").value.trim();
    var cat = $("ev-filter-category") && $("ev-filter-category").value.trim();
    if (st) params.set("status", st);
    if (cat) params.set("category", cat);
    var qs = params.toString();
    setStatus("evidence-status", "Loading evidence…");
    return api("/api/evidence" + (qs ? "?" + qs : "")).then(function (res) {
      var items = Array.isArray(res) ? res : ((res && (res.items || res.evidence)) || []);
      if (!items.length) {
        $("evidence-list").innerHTML = "<p class=\"muted\">No evidence items.</p>";
        setStatus("evidence-status", "No evidence items.");
        return;
      }
      var html = "<table><thead><tr><th>Title</th><th>Category</th><th>Status</th><th>Review due</th><th>Update status</th><th>Add note</th></tr></thead><tbody>";
      items.forEach(function (it) {
        var id = evidenceIdOf(it);
        html += "<tr><td>" + esc(it.title || "—") + "</td><td>" + esc(it.category || "—") + "</td><td>" +
          esc(it.status || "—") + "</td><td>" + esc(it.review_due || "—") + "</td><td>" +
          '<input type="text" data-ev-status-input="' + esc(String(id)) + '" value="' + esc(it.status || "") + '" aria-label="New status">' +
          ' <button type="button" data-ev-set-status="' + esc(String(id)) + '">Set status</button></td><td>' +
          '<input type="text" data-ev-note-input="' + esc(String(id)) + '" placeholder="note" aria-label="Note">' +
          ' <button type="button" data-ev-add-note="' + esc(String(id)) + '">Add note</button></td></tr>';
      });
      $("evidence-list").innerHTML = html + "</tbody></table>";
      setStatus("evidence-status", "Evidence items: " + items.length);
    }).catch(function (e) {
      $("evidence-list").innerHTML = "<p class=\"muted\">Evidence unavailable: " + esc(e.message) + "</p>";
      setStatus("evidence-status", "Evidence load failed: " + e.message, true);
    });
  }
  function addEvidence() {
    var body = {
      title: ($("ev-title").value || "").trim(),
      category: ($("ev-category").value || "").trim(),
      description: $("ev-description").value || "",
      source_ref: ($("ev-source").value || "").trim() || undefined,
      scenario_name: ($("ev-scenario").value || "").trim() || undefined,
      review_due: $("ev-review-due").value || undefined
    };
    if (!body.title || !body.category) { setStatus("evidence-status", "Title and category are required.", true); return; }
    setStatus("evidence-status", "Adding evidence…");
    return postJson("/api/evidence", body).then(function () {
      setStatus("evidence-status", "Evidence added.");
      return loadEvidence();
    }).catch(function (e) { setStatus("evidence-status", "Add failed: " + e.message, true); });
  }
  function setEvidenceStatus(id) {
    var input = document.querySelector('[data-ev-status-input="' + id + '"]');
    var status = input ? input.value.trim() : "";
    if (!status) { setStatus("evidence-status", "Enter a status first.", true); return; }
    setStatus("evidence-status", "Updating status…");
    return postJson("/api/evidence/" + encodeURIComponent(id) + "/status", { status: status })
      .then(function () { setStatus("evidence-status", "Status updated."); return loadEvidence(); })
      .catch(function (e) { setStatus("evidence-status", "Status update failed: " + e.message, true); });
  }
  function addEvidenceNote(id) {
    var input = document.querySelector('[data-ev-note-input="' + id + '"]');
    var note = input ? input.value.trim() : "";
    if (!note) { setStatus("evidence-status", "Enter a note first.", true); return; }
    setStatus("evidence-status", "Adding note…");
    return postJson("/api/evidence/" + encodeURIComponent(id) + "/notes", { note: note })
      .then(function () { setStatus("evidence-status", "Note added."); return loadEvidence(); })
      .catch(function (e) { setStatus("evidence-status", "Note failed: " + e.message, true); });
  }
  function loadEvidenceCompleteness() {
    setStatus("evidence-status", "Loading completeness…");
    return api("/api/evidence/completeness").then(function (res) {
      $("evidence-completeness").textContent = JSON.stringify(res, null, 2);
      setStatus("evidence-status", "Completeness loaded.");
    }).catch(function (e) { setStatus("evidence-status", "Completeness failed: " + e.message, true); });
  }
  function loadEvidenceReport() {
    setStatus("evidence-status", "Loading evidence report…");
    return api("/api/evidence/report").then(function (res) {
      var text = (res && typeof res === "object") ? (res.report || res.text || JSON.stringify(res, null, 2)) : String(res || "");
      $("evidence-report").innerHTML = "<pre class=\"output-box\">" + esc(text) + "</pre>" +
        ((res && res.disclaimer) ? "<p class=\"muted\">" + esc(res.disclaimer) + "</p>" : "");
      setStatus("evidence-status", "Evidence report loaded.");
    }).catch(function (e) { setStatus("evidence-status", "Report failed: " + e.message, true); });
  }
  function expireEvidence() {
    setStatus("evidence-status", "Expiring overdue evidence…");
    return postJson("/api/evidence/expire-overdue", {}).then(function (res) {
      setStatus("evidence-status", "Expired overdue: " + fmt(res && res.expired));
      return loadEvidence();
    }).catch(function (e) { setStatus("evidence-status", "Expire overdue failed: " + e.message, true); });
  }

  // ------------------------------------------------------------ v0.2 backup / restore / db status
  function loadDbStatus() {
    setStatus("backup-status", "Loading database status…");
    return api("/api/db/status").then(function (res) {
      $("db-status-box").textContent = JSON.stringify(res, null, 2);
      setStatus("backup-status", "Database status loaded.");
    }).catch(function (e) {
      $("db-status-box").textContent = "Unavailable: " + e.message;
      setStatus("backup-status", "Database status failed: " + e.message, true);
    });
  }
  function loadBackups() {
    setStatus("backup-status", "Listing backups…");
    return api("/api/backups").then(function (res) {
      var list = Array.isArray(res) ? res : [];
      if (!list.length) {
        $("backups-list").innerHTML = "<p class=\"muted\">No backups yet.</p>";
        setStatus("backup-status", "No backups.");
        return;
      }
      var html = "<table><thead><tr><th>File</th><th>Size</th><th>Verified</th><th>Action</th></tr></thead><tbody>";
      list.forEach(function (b) {
        var name = b.filename || b.path || "";
        var verified = (b.verified !== undefined ? b.verified : (b.valid !== undefined ? b.valid : b.ok));
        html += "<tr><td>" + esc(name) + "</td><td>" + fmt(b.size_bytes) + "</td><td>" + esc(String(verified)) + "</td><td>" +
          '<button type="button" data-restore-filename="' + esc(name) + '">Restore</button></td></tr>';
      });
      $("backups-list").innerHTML = html + "</tbody></table>";
      setStatus("backup-status", "Backups: " + list.length);
    }).catch(function (e) { setStatus("backup-status", "Backup list failed: " + e.message, true); });
  }
  function createBackup() {
    var filename = ($("backup-filename").value || "").trim();
    var body = filename ? { filename: filename } : {};
    setStatus("backup-status", "Creating backup…");
    return postJson("/api/backup", body).then(function (res) {
      setStatus("backup-status", "Backup created: " + ((res && res.filename) || ""));
      return loadBackups();
    }).catch(function (e) { setStatus("backup-status", "Backup failed: " + e.message, true); });
  }
  function restoreBackup(filename) {
    if (!filename) return;
    if (window.confirm && !window.confirm("Restore backup " + filename + "? The current database will be replaced.")) return;
    setStatus("backup-status", "Restoring " + filename + "…");
    return postJson("/api/restore", { filename: filename }).then(function () {
      setStatus("backup-status", "Restored: " + filename);
      loadDbStatus(); loadBackups(); loadScenarioList();
    }).catch(function (e) { setStatus("backup-status", "Restore failed: " + e.message, true); });
  }

  // ------------------------------------------------------------ v0.2 executive report
  function buildExecutiveReport() {
    setStatus("exec-status", "Building executive report…");
    var healthP = api("/api/health").catch(function (e) { return { status: "unavailable", error: e.message }; });
    var dbP = api("/api/db/status").catch(function (e) { return { error: e.message }; });
    var evP = api("/api/evidence/completeness").catch(function (e) { return { error: e.message }; });
    return Promise.all([healthP, dbP, evP]).then(function (parts) {
      var health = parts[0], db = parts[1], ev = parts[2];
      var html = "<h3>System</h3>";
      html += "<p>Health: <strong>" + esc(health.status || "—") + "</strong> · Version: " + esc(health.version || "—") + "</p>";
      html += "<p>Database: " + esc(db.path || db.database_path || db.db_path || "—") +
        " · Schema version: " + esc(String(db.schema_version !== undefined ? db.schema_version : (db.version || "—"))) + "</p>";
      html += "<h3>Forecast headlines</h3>";
      html += "<p>Dataset: " + esc(($("kpi-dataset") && $("kpi-dataset").textContent) || "—") +
        " · Opening: " + esc(($("kpi-opening") && $("kpi-opening").textContent) || "—") +
        " · Forecast closing: " + esc(($("kpi-closing") && $("kpi-closing").textContent) || "—") +
        " · Reconciled: " + esc(($("kpi-reconciled") && $("kpi-reconciled").textContent) || "—") + "</p>";
      if (state.forecast && state.forecast.closing_by_level) {
        var rows = Object.keys(state.forecast.closing_by_level).map(function (k) {
          return [k, fmt(state.forecast.closing_by_level[k])];
        });
        html += tableHtml(["Level", "Closing headcount"], rows);
      }
      html += "<h3>Evidence completeness</h3><pre class=\"output-box\">" + esc(JSON.stringify(ev, null, 2)) + "</pre>";
      html += "<p class=\"muted\">Descriptive planning information only. Synthetic demonstration data — this report does not determine legal compliance and must not be used for individual selection, ranking, dismissal or proxy inference.</p>";
      $("executive-report-body").innerHTML = html;
      setStatus("exec-status", "Executive report built.");
    }).catch(function (e) { setStatus("exec-status", "Report failed: " + e.message, true); });
  }

  // ------------------------------------------------------------ nav scrollspy (active state)
  function setActiveNavLink(hash) {
    var links = document.querySelectorAll(".section-nav a[href^='#']");
    links.forEach(function (a) {
      var on = a.getAttribute("href") === hash;
      a.classList.toggle("active", on);
      if (on) a.setAttribute("aria-current", "true"); else a.removeAttribute("aria-current");
    });
  }
  function initNavSpy() {
    var links = document.querySelectorAll(".section-nav a[href^='#']");
    if (!links.length) return;
    links.forEach(function (a) {
      a.addEventListener("click", function () { setActiveNavLink(a.getAttribute("href")); });
    });
    var ticking = false;
    function onScroll() {
      if (ticking) return;
      ticking = true;
      window.requestAnimationFrame(function () {
        ticking = false;
        var current = null;
        links.forEach(function (a) {
          var id = a.getAttribute("href");
          var el = id && document.querySelector(id);
          if (el && el.getBoundingClientRect().top <= 140) current = id;
        });
        if (current) setActiveNavLink(current);
      });
    }
    window.addEventListener("scroll", onScroll, { passive: true });
    setActiveNavLink(window.location.hash || "#executive-summary");
    onScroll();
  }

  // ------------------------------------------------------------ wiring
  function bind(id, fn) {
    var el = $(id);
    if (el) el.addEventListener("click", function () { try { fn(); } catch (e) { setStatus("overview-status", e.message, true); } });
  }

  document.addEventListener("DOMContentLoaded", function () {
    bind("btn-compare", runCompare);
    bind("btn-feasibility", runFeasibility);
    bind("btn-simulate", runSimulate);
    bind("btn-financials", runFinancials);
    bind("btn-ee", runEE);
    bind("btn-reg-refresh", loadRegulatory);
    bind("btn-reg-rollback", rollbackPackage);
    bind("btn-methodology", loadMethodologyOne);
    bind("btn-dataset", loadSelectedDataset);
    bind("btn-scenario-save", saveScenario);
    bind("btn-scenario-refresh", loadScenarioList);
    // v0.2 bindings
    bind("btn-import-preview", runImportPreview);
    bind("btn-import-commit", runImportCommit);
    bind("btn-datasets-refresh", loadDatasets);
    bind("btn-datasets-compare", compareDatasets);
    bind("btn-dataset-load-one", loadOneDataset);
    bind("btn-succession", runSuccession);
    bind("btn-evidence-add", addEvidence);
    bind("btn-evidence-refresh", loadEvidence);
    bind("btn-evidence-completeness", loadEvidenceCompleteness);
    bind("btn-evidence-report", loadEvidenceReport);
    bind("btn-evidence-expire", expireEvidence);
    bind("btn-db-status", loadDbStatus);
    bind("btn-backup-create", createBackup);
    bind("btn-backups-refresh", loadBackups);
    bind("btn-exec-report", buildExecutiveReport);
    bind("btn-exec-print", function () { window.print(); });
    // v0.3 bindings
    bind("btn-backtest", runBacktest);
    bind("btn-turnover", runTurnover);
    bind("btn-interop", validateInterop);
    bind("btn-contract", function () { showContract(false); });
    bind("btn-example", function () { showContract(true); });
    bind("btn-stress", runStress);
    bind("btn-stress-presets", loadStressPresets);

    var fileInput = $("import-file");
    if (fileInput) {
      fileInput.addEventListener("change", function () {
        var f = fileInput.files && fileInput.files[0];
        if (!f) return;
        setStatus("import-status", "Reading file locally…");
        var reader = new FileReader();
        reader.onload = function () {
          $("import-csv").value = String(reader.result || "");
          setStatus("import-status", "File loaded into the CSV box: " + f.name);
        };
        reader.onerror = function () { setStatus("import-status", "Could not read the selected file.", true); };
        reader.readAsText(f);
      });
    }

    document.addEventListener("click", function (ev) {
      var t = ev.target;
      if (t && t.getAttribute && t.getAttribute("data-activate")) activatePackage(t.getAttribute("data-activate"));
      if (t && t.getAttribute && t.getAttribute("data-delete-scenario")) deleteScenario(t.getAttribute("data-delete-scenario"));
      if (t && t.getAttribute && t.getAttribute("data-restore-filename")) restoreBackup(t.getAttribute("data-restore-filename"));
      if (t && t.getAttribute && t.getAttribute("data-ev-set-status")) setEvidenceStatus(t.getAttribute("data-ev-set-status"));
      if (t && t.getAttribute && t.getAttribute("data-ev-add-note")) addEvidenceNote(t.getAttribute("data-ev-add-note"));
    });

    loadHealth();
    loadExecutiveSummary();
    loadStressPresets();
    initNavSpy();
    loadEap();
    loadMethodologyList();
    loadDatasetList();
    loadDemo().then(function () { return loadScenarioList(); });
    loadRegulatory();
    loadDatasets();
    loadDbStatus();
    loadBackups();
    loadEvidence();
    drawLineChart("chart-overview", [], null);
    drawBarChart("chart-levels", []);
    drawLineChart("chart-compare", [], null);
    drawLineChart("chart-simulate", [], null);
    drawLineChart("chart-stress", [], null);
  });
})();
