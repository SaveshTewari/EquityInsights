/* Equity Insights dashboard logic — vanilla JS, no external libraries, works offline. */
(function () {
  "use strict";

  var COLORS = ["#0e7c7b", "#14304a", "#b7791f", "#7a4a9e", "#b3261e", "#2e7d32", "#455a8a", "#0aa3a2"];
  var state = { demo: null, forecast: null, methodology: {} };

  // A changed input invalidates both the displayed result and any in-flight reply.
  var results = {}, revisions = {}, runInputs = {}, reportRevision = 0;
  var analysisKeys = {
    "/api/transitions": "transitions", "/api/forecast": "forecast", "/api/scenarios/compare": "compare",
    "/api/financials": "financial", "/api/feasibility": "feasibility",
    "/api/simulate": "simulate", "/api/stress": "stress", "/api/ee/analysis": "ee",
    "/api/succession": "succession", "/api/backtest": "backtest",
    "/api/calibration/turnover-params": "turnover", "/api/interop/validate": "interop"
  };
  function clearPreview() {
    reportRevision++;
    $("executive-report-body").textContent = "";
    $("btn-exec-print").disabled = true;
    setStatus("exec-status", "");
  }
  function invalidate(key) {
    clearPreview();
    if (key === "simulate" && state.controller) state.controller.abort();
    delete results[key];
    revisions[key] = (revisions[key] || 0) + 1;
    var output = $(key === "compare" ? "compare-table" : key === "forecast" ? "forecast-table" : key + "-result");
    if (output) output.textContent = "";
    if (key === "forecast") {
      state.forecast = null;
      $("kpi-closing").textContent = $("kpi-reconciled").textContent = "—";
      drawLineChart("chart-overview", [], null);
      drawBarChart("chart-levels", []);
      syncExecutiveForecast();
    }
    if (key === "ee") $("ee-disclaimer").textContent = "";
    if (["compare", "simulate", "stress"].includes(key)) drawLineChart("chart-" + key, [], null, key === "simulate" ? { hideLegend: true } : null);
    if (["compare", "simulate", "stress", "ee", "succession", "feasibility", "financial"].includes(key)) {
      renderExecutiveHighlights();
    }
    setStatus(key === "forecast" ? "overview-status" : key + "-status", "Run again to update results.");
  }
  function invalidatePlan() {
    ["forecast", "financial", "feasibility", "compare", "simulate", "stress", "succession"].forEach(invalidate);
  }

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

  var pendingReads = new Map();
  function api(path, options) {
    if (options) return request(path, options);
    if (!pendingReads.has(path)) {
      pendingReads.set(path, request(path).finally(function () { pendingReads.delete(path); }));
    }
    return pendingReads.get(path);
  }
  function request(path, options) {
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
  function postJson(path, body, signal) {
    var key = analysisKeys[path];
    if (key || path.startsWith("/api/evidence")) clearPreview();
    if (key) {
      delete results[key];
      revisions[key] = (revisions[key] || 0) + 1;
    }
    var revision = revisions[key];
    return api(path, {
      method: "POST", signal: signal,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    }).then(function (value) {
      if (key) {
        if (revisions[key] !== revision) throw new Error("Inputs changed. Run again.");
        clearPreview();
        results[key] = value;
        // Record settings with each completed run. Never retain raw representation or histories here.
        if (["forecast", "compare", "financial", "simulate", "stress", "succession"].includes(key)) {
          var settings = Object.assign({}, body);
          if (settings.periods) {
            settings.n_periods = body.periods.length;
            settings.repeated_period = body.periods[0];
            delete settings.periods;
          }
          runInputs[key] = settings;
        }
        if (["compare", "simulate", "stress", "ee", "succession", "feasibility", "financial"].includes(key)) {
          renderExecutiveHighlights();
        }
      }
      return value;
    });
  }

  // ------------------------------------------------------------ charts (canvas, no deps)
  var chartState = {};
  function renderLineChart(canvasId, series, band, opts) {
    var canvas = $(canvasId);
    if (!canvas || !canvas.getContext) return;
    var hideLegend = Boolean(opts && opts.hideLegend);
    var ctx = canvas.getContext("2d");
    var W = canvas.width, H = canvas.height;
    ctx.clearRect(0, 0, W, H);
    var legendColumns = Math.max(1, Math.floor((W - 66) / 150));
    var legendRows = hideLegend ? 0 : Math.ceil((series.length + (band ? 1 : 0)) / legendColumns);
    var padL = 52, padR = 14, padT = hideLegend ? 16 : (30 + 16 * Math.max(0, legendRows - 1)), padB = 26;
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
    ctx.font = "11px sans-serif"; ctx.lineWidth = 1; ctx.strokeStyle = "#d8e0e7"; ctx.fillStyle = "#63707d";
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
      if (!hideLegend) {
        // legend
        var lx = padL + (idx % legendColumns) * 150, ly = Math.floor(idx / legendColumns) * 16;
        ctx.fillStyle = s.color || COLORS[idx % COLORS.length];
        ctx.fillRect(lx, ly + 8, 14, 4);
        ctx.fillStyle = "#1c2733";
        ctx.fillText(String(s.label || ("Series " + (idx + 1))).slice(0, 22), lx + 19, ly + 14, 127);
      }
    });
    if (band && !hideLegend) {
      var bx = padL + (series.length % legendColumns) * 150, by = Math.floor(series.length / legendColumns) * 16;
      ctx.fillStyle = "rgba(14,124,123,0.45)"; ctx.fillRect(bx, by + 8, 14, 6);
      ctx.fillStyle = "#1c2733"; ctx.fillText("P5 / P50 / P95 band", bx + 19, by + 14);
    }
    ctx.fillStyle = "#63707d";
    ctx.fillText("period →", padL + plotW - 52, H - 6);
  }
  function drawLineChart(canvasId, series, band, opts) {
    var safeSeries = Array.isArray(series) ? series.slice() : [];
    var safeBand = band ? { lower: (band.lower || []).slice(), upper: (band.upper || []).slice() } : null;
    chartState[canvasId] = { type: "line", series: safeSeries, band: safeBand, opts: opts || null };
    renderLineChart(canvasId, safeSeries, safeBand, opts);
  }

  function renderBarChart(canvasId, entries) {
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
      if (label.length > 16) label = label.slice(0, 15) + "…";
      ctx.fillText(label, x, H - 18, Math.max(40, slot - 8));
    });
    ctx.lineWidth = 1; ctx.strokeStyle = "#d8e0e7";
    ctx.beginPath(); ctx.moveTo(padL, padT + plotH); ctx.lineTo(padL + plotW, padT + plotH); ctx.stroke();
  }
  function drawBarChart(canvasId, entries) {
    var safeEntries = Array.isArray(entries) ? entries.slice() : [];
    chartState[canvasId] = { type: "bar", entries: safeEntries };
    renderBarChart(canvasId, safeEntries);
  }
  function redrawChartsIn(container) {
    if (!container || typeof container.querySelectorAll !== "function") return;
    container.querySelectorAll("canvas[id]").forEach(function (canvas) {
      var entry = chartState[canvas.id];
      if (!entry) return;
      if (entry.type === "line") renderLineChart(canvas.id, entry.series, entry.band, entry.opts);
      else if (entry.type === "bar") renderBarChart(canvas.id, entry.entries);
      else if (entry.type === "exec-line") renderExecTrajectoryChart(canvas.id, entry.points, entry.labels);
      else if (entry.type === "exec-hbar") renderExecLevelChart(canvas.id, entry.entries);
    });
  }

  function renderExecTrajectoryChart(canvasId, points, labels) {
    var canvas = $(canvasId);
    if (!canvas || !canvas.getContext) return;
    var ctx = canvas.getContext("2d");
    var W = canvas.width, H = canvas.height;
    ctx.clearRect(0, 0, W, H);
    if (!points || !points.length) {
      ctx.fillStyle = "#526272";
      ctx.font = "12px sans-serif";
      ctx.fillText("No forecast data to chart yet.", 20, 36);
      return;
    }
    var padL = 52, padR = 26, padT = 22, padB = 30;
    var plotW = W - padL - padR, plotH = H - padT - padB;
    if (plotW <= 0 || plotH <= 0) return;

    var min = Math.min.apply(null, points), max = Math.max.apply(null, points);
    if (min === max) { min -= 1; max += 1; }
    var span = max - min;
    var lo = min - span * 0.14;
    var hi = max + span * 0.18;
    if (lo < 0 && min >= 0) lo = 0;

    function xAt(i) { return points.length <= 1 ? padL + plotW / 2 : padL + (i / (points.length - 1)) * plotW; }
    function yAt(v) { return padT + plotH - ((v - lo) / (hi - lo)) * plotH; }

    // Gridlines + Y-axis labels
    ctx.lineWidth = 1;
    ctx.font = "10.5px sans-serif";
    for (var g = 0; g <= 4; g++) {
      var val = lo + (hi - lo) * (g / 4);
      var y = yAt(val);
      ctx.strokeStyle = g === 0 ? "#c5d1dc" : "#e6edf3";
      ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(padL + plotW, y); ctx.stroke();
      ctx.fillStyle = "#526272";
      ctx.fillText(fmt(Math.round(val * 10) / 10), 8, y + 3.5);
    }

    // Soft area fill under curve
    if (points.length > 1) {
      ctx.beginPath();
      points.forEach(function (v, i) {
        var x = xAt(i), y = yAt(v);
        if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      });
      ctx.lineTo(xAt(points.length - 1), padT + plotH);
      ctx.lineTo(xAt(0), padT + plotH);
      ctx.closePath();
      ctx.fillStyle = "rgba(14, 124, 123, 0.12)";
      ctx.fill();
    }

    // Primary trajectory line
    ctx.strokeStyle = "#0e7c7b";
    ctx.lineWidth = 2.4;
    ctx.beginPath();
    points.forEach(function (v, i) {
      var x = xAt(i), y = yAt(v);
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    });
    ctx.stroke();

    // Data markers & clean endpoint callouts
    var step = points.length > 10 ? Math.ceil(points.length / 8) : 1;
    points.forEach(function (v, i) {
      var x = xAt(i), y = yAt(v);
      var isFirst = i === 0, isLast = i === points.length - 1;
      ctx.fillStyle = isLast ? "#14304a" : "#0e7c7b";
      ctx.beginPath();
      ctx.arc(x, y, isFirst || isLast ? 4 : 2.6, 0, Math.PI * 2);
      ctx.fill();
      if (isFirst || isLast) {
        ctx.fillStyle = "#162433";
        ctx.font = "bold 11px sans-serif";
        var labelTxt = fmt(v);
        var tx = isLast && points.length > 1 ? Math.max(padL, x - 34) : Math.max(padL, x - 6);
        var ty = y - 10;
        if (ty < 12) ty = y + 16;
        ctx.fillText(labelTxt, tx, ty);
      }
      if (isFirst || isLast || i % step === 0) {
        ctx.fillStyle = "#526272";
        ctx.font = "10.5px sans-serif";
        var xl = (labels && labels[i]) || ("P" + i);
        var lx = isLast && points.length > 1 ? Math.max(padL, x - 16) : Math.max(padL - 8, x - 10);
        ctx.fillText(xl, lx, H - 10);
      }
    });

    // Minimal legend top-left
    ctx.fillStyle = "#0e7c7b";
    ctx.fillRect(padL, 6, 12, 3);
    ctx.fillStyle = "#526272";
    ctx.font = "10.5px sans-serif";
    ctx.fillText("Total headcount (opening → closing)", padL + 16, 11);
  }
  function drawExecTrajectoryChart(canvasId, points, labels) {
    var safePoints = Array.isArray(points) ? points.slice() : [];
    var safeLabels = Array.isArray(labels) ? labels.slice() : [];
    chartState[canvasId] = { type: "exec-line", points: safePoints, labels: safeLabels };
    renderExecTrajectoryChart(canvasId, safePoints, safeLabels);
  }

  function renderExecLevelChart(canvasId, entries) {
    var canvas = $(canvasId);
    if (!canvas || !canvas.getContext) return;
    var ctx = canvas.getContext("2d");
    var W = canvas.width, H = canvas.height;
    ctx.clearRect(0, 0, W, H);
    if (!entries || !entries.length) {
      ctx.fillStyle = "#526272";
      ctx.font = "12px sans-serif";
      ctx.fillText("No closing level data yet.", 20, 36);
      return;
    }
    var sorted = entries.slice().sort(function (a, b) { return Number(b.value) - Number(a.value); });
    var shown = sorted.slice(0, 7);
    var max = Math.max.apply(null, shown.map(function (e) { return Number(e.value) || 0; }));
    if (max <= 0) max = 1;
    var total = entries.reduce(function (acc, e) { return acc + (Number(e.value) || 0); }, 0);

    var padL = 152, padR = 76, padT = 12, padB = 10;
    var plotW = W - padL - padR, plotH = H - padT - padB;
    var slot = plotH / shown.length;
    var barH = Math.min(18, Math.max(8, slot * 0.6));

    shown.forEach(function (e, i) {
      var val = Number(e.value) || 0;
      var bw = Math.max(val > 0 ? 3 : 0, (val / max) * plotW);
      var cy = padT + i * slot + slot / 2;
      var y = cy - barH / 2;

      // Track background
      ctx.fillStyle = "#eef3f7";
      ctx.fillRect(padL, y, plotW, barH);
      // Value bar
      ctx.fillStyle = i === 0 ? "#14304a" : "#0e7c7b";
      ctx.fillRect(padL, y, bw, barH);

      // Left label
      var lbl = String(e.label || "—");
      if (lbl.length > 26) lbl = lbl.slice(0, 25) + "…";
      ctx.fillStyle = "#162433";
      ctx.font = "11px sans-serif";
      ctx.fillText(lbl, 10, cy + 4, padL - 16);

      // Right value + share
      var share = total > 0 ? Math.round((val / total) * 1000) / 10 : 0;
      ctx.fillStyle = "#162433";
      ctx.font = "bold 10.5px sans-serif";
      ctx.fillText(fmt(val) + " (" + fmt(share) + "%)", padL + plotW + 6, cy + 3.5, padR - 8);
    });
  }
  function drawExecLevelChart(canvasId, entries) {
    var safeEntries = Array.isArray(entries) ? entries.slice() : [];
    chartState[canvasId] = { type: "exec-hbar", entries: safeEntries };
    renderExecLevelChart(canvasId, safeEntries);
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
    if (demo.plan) return Array(demo.horizon).fill(demo.plan);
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
    if (demo.plan) return demo.plan.recruitment_by_level;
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
    var salaries = demoSalary(demo);
    var levels = new Set(Object.keys(demoOpening(demo)));
    demoPeriods(demo).forEach(function (period) {
      Object.entries(period.recruitment_by_level).forEach(function (entry) {
        if (entry[1] > 0) levels.add(entry[0]);
      });
      period.promotions.forEach(function (flow) { if (flow.count > 0) levels.add(flow.to_level); });
    });
    var missing = Array.from(levels).filter(function (level) { return !Object.hasOwn(salaries, level); });
    if (Array.from(document.querySelectorAll("#financial input")).some(function (el) {
      return !el.value || !el.checkValidity();
    })) throw new Error("Complete all Financial Intelligence inputs. Enter zero explicitly if applicable.");
    if (missing.length) throw new Error("Enter salaries under Forecast assumptions for " + missing.join(", "));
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
    if (state.dirty) throw new Error("Apply or reset the edited forecast assumptions first.");
    if (!state.demo) throw new Error("Synthetic demonstration dataset not loaded yet — please wait or reload.");
    return state.demo;
  }

  // ------------------------------------------------------------ overview
  function loadHealth() {
    return api("/api/health").then(function (h) {
      var badge = $("health-badge");
      badge.textContent = "● " + (h.status || "ok");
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
    var pending = postJson("/api/forecast", { opening_by_level: demoOpening(demo), periods: periods });
    var revision = revisions.forecast;
    return pending
      .then(function (res) {
        if (revision !== revisions.forecast) return;
        state.forecast = res;
        $("forecast-table").innerHTML = tableHtml(["Period", "Opening", "Closing", "Net change"],
          res.records.map(function (r, i) {
            return [i + 1, fmt(r.opening_total), fmt(r.closing_total), fmt(r.closing_total - r.opening_total)];
          }));
        $("kpi-closing").textContent = fmt(res.closing_total);
        $("kpi-reconciled").textContent = res.reconciled ? "Yes ✓" : "No ✗";
        var series = [Object.values(demoOpening(demo)).reduce(function (a, b) { return a + numOr(b, 0); }, 0)];
        (res.records || []).forEach(function (r) { series.push(numOr(r.closing_total, 0)); });
        drawLineChart("chart-overview", [{ label: "Closing headcount", data: series }], null);
        var entries = Object.keys(res.closing_by_level || {}).map(function (k) {
          return { label: k, value: res.closing_by_level[k] };
        });
        drawBarChart("chart-levels", entries);
        syncExecutiveForecast();
        setStatus("overview-status", "Forecast reconciled: " + String(res.reconciled) + " · periods: " + (res.records || []).length);
      })
      .catch(function (e) {
        if (revision !== revisions.forecast) return;
        setStatus("overview-status", "Forecast unavailable: " + e.message, true);
        $("kpi-closing").textContent = "—";
        $("kpi-reconciled").textContent = "—";
        syncExecutiveForecast();
      });
  }

  function applyPlan() {
    invalidatePlan();
    state.dirty = true;
    try {
      var horizon = $("plan-horizon").valueAsNumber;
      if (!Number.isInteger(horizon) || horizon < 1 || horizon > 12) throw new Error("Use 1 to 12 whole periods.");
      var plan = JSON.parse($("plan-input").value);
      var salary = JSON.parse($("plan-salary").value);
      if (!salary || Array.isArray(salary) || typeof salary !== "object" ||
          Object.values(salary).some(function (n) { return !Number.isFinite(n) || n < 0; })) throw new Error("Use non-negative salaries by level.");
      var required = ["voluntary_turnover_rate", "involuntary_turnover_rate", "retirement_rate", "recruitment_by_level", "promotions"];
      if (!plan || required.some(function (k) { return plan[k] == null; }) ||
          Object.keys(plan).some(function (k) { return !required.includes(k); })) throw new Error("Keep all five plan fields. Reset to see the format.");
      state.demo = Object.assign({}, state.source, { plan: plan, horizon: horizon, salary_by_level: salary });
      state.dirty = false;
      return loadOverviewForecast();
    } catch (e) { setStatus("overview-status", e.message, true); }
  }

  function selectDataset(data, saved) {
    if (state.source && state.source !== data) {
      // Separate inputs remain editable, but results need review for a new organisation.
      ["ee", "turnover", "backtest", "transitions"].forEach(function (key) {
        invalidate(key);
        setStatus(key + "-status", "Dataset changed. Review the separate input before running again.");
      });
    }
    state.source = data;
    var opening = demoOpening(data);
    var datasetTitle = data.label || data.name || "—";
    var totalOpening = Object.values(opening).reduce(function (a, b) { return a + numOr(b, 0); }, 0);
    var dsEl = $("kpi-dataset");
    dsEl.textContent = datasetTitle;
    if (typeof dsEl.setAttribute === "function") dsEl.setAttribute("title", datasetTitle);
    $("kpi-opening").textContent = fmt(totalOpening);
    syncExecutiveForecast();
    $("dataset-summary").textContent = JSON.stringify({ dataset: data.label, opening_by_level: opening }, null, 2);
    var humanSummary = $("dataset-summary-human");
    if (humanSummary) {
      var levelEntries = Object.keys(opening).map(function (k) {
        var cnt = numOr(opening[k], 0);
        var share = totalOpening > 0 ? fmt(Math.round((cnt / totalOpening) * 1000) / 10) + "%" : "—";
        return [k, fmt(cnt), share];
      });
      var isImported = String(datasetTitle).indexOf("Imported aggregate") === 0;
      humanSummary.innerHTML =
        '<div class="dataset-summary-head"><span class="dataset-summary-title">' + esc(datasetTitle) +
        '</span><span class="pill' + (isImported ? "" : " pill-warn") + '">' + (isImported ? "Imported aggregate" : "Synthetic") + '</span></div>' +
        '<div class="dataset-summary-meta"><span>Opening headcount: <strong>' + fmt(totalOpening) +
        '</strong></span><span>Occupational levels: <strong>' + fmt(levelEntries.length) + '</strong></span></div>' +
        (levelEntries.length ? tableHtml(["Occupational level", "Headcount", "Share"], levelEntries) : '<p class="muted">No levels in dataset.</p>');
    }
    $("plan-input").value = JSON.stringify(saved ? saved.plan : demoPeriods(data)[0], null, 2);
    $("plan-salary").value = JSON.stringify(saved ? saved.salary_by_level : demoSalary(data), null, 2);
    $("plan-horizon").value = saved ? saved.horizon : 1;
    return applyPlan();
  }

  function loadDemo() {
    var revision = revisions.forecast;
    return api("/api/synthetic/hospitality").then(function (demo) {
      if (revision === revisions.forecast) return selectDataset(demo);
    }).catch(function (e) {
      if (revision === revisions.forecast) setStatus("overview-status", e.message, true);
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
  function setExecTag(id, text, tone) {
    var el = $(id);
    if (!el) return;
    el.textContent = text;
    el.className = "exec-mini-tag" + (tone ? " is-" + tone : "");
  }
  function syncExecutiveForecast() {
    var datasetLabel = ($("kpi-dataset") && $("kpi-dataset").textContent) || "—";
    var isImported = datasetLabel.indexOf("Imported aggregate") === 0;
    var openingObj = state.demo ? demoOpening(state.demo) : (state.source ? demoOpening(state.source) : null);
    var openingTotal = openingObj ? Object.values(openingObj).reduce(function (a, b) { return a + numOr(b, 0); }, 0) : null;
    var f = state.forecast;
    var periodCount = f && Array.isArray(f.records) ? f.records.length : null;

    var openEl = $("exec-kpi-opening");
    if (openEl) openEl.textContent = openingTotal !== null ? fmt(openingTotal) : "—";
    var openSub = $("exec-kpi-opening-sub");
    if (openSub) {
      var lvlCount = openingObj ? Object.keys(openingObj).length : 0;
      openSub.textContent = openingObj ? (datasetLabel + " · " + lvlCount + " level" + (lvlCount === 1 ? "" : "s")) : "No dataset loaded";
    }
    setExecTag("exec-kpi-dataset-tag", openingObj ? (isImported ? "imported" : "synthetic") : "source", isImported ? "ok" : "");

    var dsPill = $("exec-dataset-pill");
    if (dsPill) {
      if (openingObj) {
        var shortDs = datasetLabel.indexOf(" — ") > 0 ? datasetLabel.split(" — ")[0] : datasetLabel;
        var pillTxt = shortDs + (periodCount !== null ? " · " + periodCount + " period" + (periodCount === 1 ? "" : "s") : "");
        dsPill.textContent = pillTxt;
        if (typeof dsPill.setAttribute === "function") dsPill.setAttribute("title", datasetLabel);
      } else {
        dsPill.textContent = "Loading dataset…";
      }
    }

    var closeEl = $("exec-kpi-closing");
    var closeSub = $("exec-kpi-closing-sub");
    var deltaBadge = $("exec-traj-delta");
    var trajMeta = $("exec-traj-meta");
    var levelsMeta = $("exec-levels-meta");

    if (f && f.closing_total !== undefined && f.closing_total !== null) {
      if (closeEl) closeEl.textContent = fmt(f.closing_total);
      var delta = openingTotal !== null ? (Number(f.closing_total) - openingTotal) : null;
      var deltaStr = delta !== null ? ((delta > 0 ? "+" : "") + fmt(delta)) : "—";
      if (closeSub) {
        closeSub.textContent = "Net " + deltaStr + (periodCount !== null ? " · " + periodCount + " period" + (periodCount === 1 ? "" : "s") : "");
      }
      setExecTag("exec-kpi-reconciled-pill", f.reconciled ? "reconciled" : "check", f.reconciled ? "ok" : "bad");

      if (deltaBadge) {
        deltaBadge.textContent = (delta > 0 ? "+" : "") + fmt(delta) + " net";
        deltaBadge.className = "exec-delta-badge" + (delta > 0 ? " is-pos" : (delta < 0 ? " is-neg" : ""));
        deltaBadge.hidden = delta === null;
      }
      if (trajMeta && openingTotal !== null) {
        trajMeta.textContent = "Opening " + fmt(openingTotal) + " → closing " + fmt(f.closing_total) + (periodCount !== null ? " over " + periodCount + " period" + (periodCount === 1 ? "" : "s") : "");
      }
      var series = openingTotal !== null ? [openingTotal] : [];
      var labels = openingTotal !== null ? ["Open"] : [];
      (f.records || []).forEach(function (r, idx) {
        series.push(numOr(r.closing_total, 0));
        labels.push("P" + (idx + 1));
      });
      drawExecTrajectoryChart("chart-exec-trajectory", series, labels);

      var entries = Object.keys(f.closing_by_level || {}).map(function (k) {
        return { label: k, value: f.closing_by_level[k] };
      });
      if (levelsMeta) levelsMeta.textContent = entries.length + " occupational level" + (entries.length === 1 ? "" : "s") + " projected";
      drawExecLevelChart("chart-exec-levels", entries);
    } else {
      if (closeEl) closeEl.textContent = "—";
      if (closeSub) closeSub.textContent = state.dirty ? "Inputs changed — apply forecast" : "Awaiting forecast result";
      setExecTag("exec-kpi-reconciled-pill", state.dirty ? "stale" : "pending", state.dirty ? "warn" : "");
      if (deltaBadge) deltaBadge.hidden = true;
      if (trajMeta) trajMeta.textContent = "Opening to forecast closing headcount";
      if (levelsMeta) levelsMeta.textContent = "Projected headcount distribution";
      drawExecTrajectoryChart("chart-exec-trajectory", [], []);
      drawExecLevelChart("chart-exec-levels", []);
    }
  }
  function humanStatus(s) {
    if (!s) return "unknown";
    var cleaned = String(s).replace(/_/g, " ");
    return cleaned.charAt(0).toUpperCase() + cleaned.slice(1);
  }
  function metricRow(name, val, tone) {
    return '<div class="exec-metric-row"><span class="exec-metric-name">' + esc(name) +
      '</span><span class="exec-metric-val' + (tone ? " is-" + tone : "") + '">' + esc(val) + "</span></div>";
  }
  function renderExecutiveHighlights() {
    // 1. Scenarios, Monte Carlo & Stress
    var scenEl = $("exec-panel-scenarios");
    if (scenEl) {
      var sHtml = "";
      if (results.compare && results.compare.scenarios) {
        var cNames = Object.keys(results.compare.scenarios);
        var bName = results.compare.baseline || cNames[0];
        var bVal = results.compare.scenarios[bName] ? results.compare.scenarios[bName].final_total : null;
        sHtml += metricRow("Scenario baseline (" + bName + ")", fmt(bVal));
        cNames.filter(function (n) { return n !== bName; }).slice(0, 2).forEach(function (n) {
          var s = results.compare.scenarios[n];
          var d = s.deviation_from_baseline_final;
          var dTxt = d !== undefined && d !== null ? " (" + (d > 0 ? "+" : "") + fmt(d) + ")" : "";
          sHtml += metricRow(n, fmt(s.final_total) + dTxt, d < 0 ? "warn" : (d > 0 ? "ok" : ""));
        });
      }
      if (results.simulate && Array.isArray(results.simulate.periods) && results.simulate.periods.length) {
        var lastP = results.simulate.periods[results.simulate.periods.length - 1];
        var p5 = lastP.closing_total_p5 !== undefined ? lastP.closing_total_p5 : lastP.p5;
        var p50 = lastP.closing_total_p50 !== undefined ? lastP.closing_total_p50 : lastP.p50;
        var p95 = lastP.closing_total_p95 !== undefined ? lastP.closing_total_p95 : lastP.p95;
        sHtml += metricRow("Monte Carlo P50 (P5–P95)", fmt(p50) + " (" + fmt(p5) + "–" + fmt(p95) + ")");
      }
      if (results.stress && results.stress.stressed_closing_total !== undefined) {
        var st = results.stress;
        var sd = st.delta_total;
        sHtml += metricRow("Stress closing (vs base)", fmt(st.stressed_closing_total) + (sd !== undefined && sd !== null ? " (" + (sd > 0 ? "+" : "") + fmt(sd) + ")" : ""), sd < 0 ? "bad" : "");
        if (st.total_delta !== undefined && st.total_delta !== null) {
          sHtml += metricRow("Stress cost change (" + (st.currency || "") + ")", (st.total_delta > 0 ? "+" : "") + fmt(st.total_delta), st.total_delta > 0 ? "warn" : "");
        }
      }
      scenEl.innerHTML = sHtml || '<p class="exec-empty">No scenario, simulation, or stress results yet. Run those workspaces to surface comparisons and downside exposure here.</p>';
    }

    // 2. Employment Equity (suppression strictly enforced!) & Succession
    var eqEl = $("exec-panel-equity");
    if (eqEl) {
      var eHtml = "";
      if (results.ee) {
        var ee = results.ee;
        var supCount = numOr(ee.suppressed_count, 0);
        eHtml += metricRow("EE status", humanStatus(ee.status || "computed"), supCount > 0 ? "warn" : "ok");
        eHtml += metricRow("Suppressed groups", fmt(supCount) + (supCount > 0 ? " withheld" : ""), supCount > 0 ? "warn" : "");
        var eeRows = [];
        Object.keys(ee.levels || {}).forEach(function (level) {
          var lvl = ee.levels[level];
          Object.keys(lvl.groups || {}).forEach(function (group) {
            var g = lvl.groups[group];
            eeRows.push([
              level + " · " + group,
              g.workforce_share == null ? "Withheld" : fmt(100 * g.workforce_share) + "%",
              g.target_percent !== undefined ? fmt(g.target_percent) + "%" : "—",
              g.representation_gap !== undefined ? fmt(100 * g.representation_gap) + " pp" : "—"
            ]);
          });
        });
        if (eeRows.length) {
          eHtml += '<table class="exec-mini-table"><thead><tr><th class="col-lvl">Level · Group</th><th class="num col-num">Actual</th><th class="num col-num">Target</th><th class="num col-num">Gap</th></tr></thead><tbody>' +
            eeRows.slice(0, 3).map(function (r) {
              return "<tr><td class=\"col-lvl\" title=\"" + esc(r[0]) + "\">" + esc(r[0]) + "</td><td class=\"num col-num\">" + esc(r[1]) +
                "</td><td class=\"num col-num\">" + esc(r[2]) + "</td><td class=\"num col-num\">" + esc(r[3]) + "</td></tr>";
            }).join("") + "</tbody></table>";
        }
      }
      if (results.succession) {
        var suc = results.succession;
        var wCount = Array.isArray(suc.warnings) ? suc.warnings.length : 0;
        eHtml += metricRow("Succession warnings", String(wCount), wCount > 0 ? "warn" : "ok");
      }
      eqEl.innerHTML = eHtml || '<p class="exec-empty">No representation or succession analysis run yet. Small-group suppression is enforced whenever EE results appear here.</p>';
    }

    // 3. Feasibility & Financials
    var riskEl = $("exec-panel-risk");
    if (riskEl) {
      var rHtml = "";
      if (results.feasibility) {
        var fb = results.feasibility;
        var tone = fb.status === "feasible" ? "ok" : (fb.status === "infeasible" ? "bad" : "warn");
        rHtml += metricRow("Plan feasibility", humanStatus(fb.status || "unknown"), tone);
        var bCount = Array.isArray(fb.binding_constraints) ? fb.binding_constraints.length : 0;
        rHtml += metricRow("Binding constraints", String(bCount), bCount > 0 ? "warn" : "");
      }
      if (results.financial) {
        var fin = results.financial;
        rHtml += metricRow("Projected total cost", fmt(fin.total_cost) + (fin.currency ? " " + fin.currency : ""));
        rHtml += metricRow("Financial closing HC", fmt(fin.closing_total));
      }
      riskEl.innerHTML = rHtml || '<p class="exec-empty">No feasibility or financial projection run yet. Run those workspaces to inspect constraints and cost totals here.</p>';
    }
  }
  function renderExecutiveEvidence(ev) {
    var el = $("exec-summary-evidence");
    var sub = $("exec-summary-evidence-sub");
    if (!el) return;
    var ratio = findNumberByKeys(ev, ["coverage_ratio", "completeness_score", "completeness_ratio", "percent_complete", "completeness_percent", "complete_ratio", "ratio", "completeness"], 0);
    if (ratio !== null) {
      var pct = ratio <= 1 ? Math.round(ratio * 1000) / 10 : Math.round(ratio * 10) / 10;
      el.textContent = fmt(pct) + "%";
      if (sub) {
        var cats = ev && ev.by_category && typeof ev.by_category === "object" ? Object.values(ev.by_category) : null;
        var covered = cats ? cats.filter(function (v) { return Number(v) > 0; }).length : null;
        var parts = [];
        if (covered !== null) parts.push(covered + "/" + cats.length + " categories");
        if (ev && ev.total !== undefined) parts.push(fmt(ev.total) + " item" + (ev.total === 1 ? "" : "s"));
        if (ev && ev.overdue_review !== undefined) parts.push(fmt(ev.overdue_review) + " overdue");
        sub.textContent = parts.length ? parts.join(" · ") : "Categories represented";
      }
    } else {
      var count = findNumberByKeys(ev, ["total", "total_items", "n_items", "items_count", "count"], 0);
      el.textContent = count !== null ? fmt(count) + " item(s)" : "loaded";
      if (sub) sub.textContent = count !== null ? "Tracked in evidence register" : "Evidence register loaded";
    }
  }
  function refreshExecutiveEvidence(fresh) {
    var revision = revisions.executiveEvidence = (revisions.executiveEvidence || 0) + 1;
    var p = fresh ? request("/api/evidence/completeness") : api("/api/evidence/completeness");
    return p.then(function (ev) {
      if (revision !== revisions.executiveEvidence) return;
      renderExecutiveEvidence(ev);
    }).catch(function () {
      if (revision !== revisions.executiveEvidence) return;
      var el = $("exec-summary-evidence");
      var sub = $("exec-summary-evidence-sub");
      if (el) el.textContent = "unavailable";
      if (sub) sub.textContent = "Could not reach evidence endpoint";
    });
  }
  function loadExecutiveSummary() {
    setStatus("executive-summary-status", "Loading…");
    var healthP = api("/api/health").then(function (h) {
      var el = $("exec-summary-health");
      if (el) {
        el.textContent = (h.status || "ok") + " · v" + (h.version || "");
        el.className = "exec-sys-val " + ((h.status || "ok") === "ok" ? "is-ok" : "is-bad");
      }
    }).catch(function (e) {
      var el = $("exec-summary-health");
      if (el) { el.textContent = "unavailable"; el.className = "exec-sys-val is-bad"; }
      setStatus("executive-summary-status", "Health unavailable: " + e.message, true);
    });
    var dbP = api("/api/db/status").then(function (db) {
      var el = $("exec-summary-db");
      if (!el) return;
      var schema = db.schema_version !== undefined ? db.schema_version : db.version;
      var exists = db.exists !== undefined ? (db.exists ? "exists" : "missing") : "?";
      el.textContent = exists + " · schema " + (schema !== undefined && schema !== null ? schema : "—");
      el.className = "exec-sys-val " + (db.exists && db.integrity_ok !== false ? "is-ok" : "is-bad");
    }).catch(function () {
      var el = $("exec-summary-db");
      if (el) { el.textContent = "unavailable"; el.className = "exec-sys-val is-bad"; }
    });
    var regP = api("/api/regulatory/active").then(function (res) {
      var active = res && res.active !== undefined ? res.active : res;
      renderRegulatoryIndicator(active ? active : null);
    }).catch(function (e) {
      var el = $("exec-summary-regulatory");
      if (el) el.textContent = "unavailable";
      var sub = $("exec-summary-regulatory-sub");
      if (sub) sub.textContent = "Regulatory status unavailable";
      var warnEl = $("exec-summary-reg-warning");
      if (warnEl) { warnEl.hidden = false; warnEl.textContent = "Warning: regulatory status unavailable (" + e.message + ")."; }
    });
    var evP = refreshExecutiveEvidence(false);
    return Promise.all([healthP, dbP, regP, evP]).then(function () {
      setStatus("executive-summary-status", "Updated.");
    });
  }

  // ------------------------------------------------------------ scenarios compare
  function runCompare() {
    var demo = requireDemo();
    var names = $("compare-names").value.split(",").map(function (s) { return s.trim(); }).filter(Boolean);
    var nPeriods = $("compare-periods").valueAsNumber;
    if (!Number.isInteger(nPeriods) || nPeriods < 1 || nPeriods > 120) return setStatus("compare-status", "Use 1 to 120 whole periods.", true);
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
    if (!el.checkValidity()) throw new Error("Check " + el.closest("label").textContent.trim() + ".");
    return el.value === "" ? null : el.valueAsNumber;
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
      financial_assumptions: constraints.max_budget_per_period == null ? null : buildFinancialAssumptions(demo)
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
    body.recruitment_distribution = $("sim-distribution").value;
    body.stochastic_promotions = $("sim-promotions").checked;
    body.sensitivity = $("sim-sensitivity").checked;
    body.turnover_sd = $("sim-volatility").valueAsNumber;
    body.recruitment_sd_fraction = $("sim-hiring").valueAsNumber;
    body.negbin_dispersion = $("sim-dispersion").valueAsNumber;
    if (![body.turnover_sd, body.recruitment_sd_fraction, body.negbin_dispersion].every(function (x) {
      return Number.isFinite(x) && x >= 0;
    }) || body.negbin_dispersion === 0) {
      setStatus("simulate-status", "Enter non-negative deviations and a positive dispersion.", true);
      return;
    }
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
    state.controller = new AbortController();
    $("btn-cancel-sim").disabled = false;
    return postJson("/api/simulate", body, state.controller.signal).then(function (res) {
      var ps = res.periods || [];
      function pick(p, keys) {
        for (var i = 0; i < keys.length; i++) if (p[keys[i]] !== undefined && p[keys[i]] !== null) return Number(p[keys[i]]);
        return null;
      }
      var p5 = ps.map(function (p) { return pick(p, ["closing_total_p5", "p5"]); });
      var p50 = ps.map(function (p) { return pick(p, ["closing_total_p50", "p50"]); });
      var p95 = ps.map(function (p) { return pick(p, ["closing_total_p95", "p95"]); });
      drawLineChart("chart-simulate", [
        { label: "P50 (median)", data: ps.map(function (p, i) { return p50[i]; }), color: "#14304a" }
      ], { lower: p5, upper: p95 }, { hideLegend: true });
      var prob = (res.probability_at_least_target === null || res.probability_at_least_target === undefined)
        ? "n/a (no target set)" : fmt(Math.round(Number(res.probability_at_least_target) * 1000) / 10) + "%";
      var rows = ps.map(function (p, i) {
        return [String(i + 1), fmt(p5[i]), fmt(p50[i]), fmt(p95[i]), fmt(p.mean), fmt(p.std)];
      });
      $("simulate-result").innerHTML =
        "<div class=\"result-meta\"><span>Deterministic closing: <strong>" + fmt(res.deterministic_closing_total) + "</strong></span>" +
        "<span>P(&ge; target): <strong>" + esc(prob) + "</strong></span>" +
        "<span>Simulations: <strong>" + fmt(res.n_sims) + "</strong></span>" +
        "<span>Seed: <strong>" + fmt(res.seed) + "</strong></span></div>" +
        tableHtml(["Period", "P5", "P50", "P95", "Mean", "Std"], rows) +
        "<p>" + esc(res.methodology) + "</p>" +
        (res.baseline_adjusted ? "<p>Reference adjusted for exit rates or unavailable promotions.</p>" : "") +
        (res.sensitivity ? tableHtml(["Changed assumption", "Mean final change"], Object.entries(res.sensitivity)
          .map(function (pair) { return [pair[0].replace(/_/g, " "), fmt(pair[1])]; })) : "");
      setStatus("simulate-status", "Simulation complete (seed " + res.seed + ").");
    }).catch(function (e) {
      if (e.name === "AbortError") setStatus("simulate-status", "Simulation cancelled.");
      else setStatus("simulate-status", "Simulation failed: " + e.message, true);
    }).finally(function () {
      state.controller = null;
      $("btn-cancel-sim").disabled = true;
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
      html += "<div class=\"result-meta\"><span>Baseline final: <strong>" + fmt(bTot) + "</strong></span>" +
        "<span>Stressed final: <strong>" + fmt(sTot) + "</strong></span>" +
        "<span>Headcount change: <strong>" + fmt(deltaTotal) + "</strong></span></div>";
    }
    html += "<p class=\"muted\">Costs across all periods (" + esc(res.currency) + "), excluding vacancy proxy</p>" +
      tableHtml(["Baseline cost", "Stressed cost", "Cost change", "Vacancy proxy"], [
        [fmt(res.baseline_total), fmt(res.stressed_total), fmt(res.total_delta), fmt(res.shortfall_total)]
      ]);
    if (baseline.length || stressed.length) {
      drawLineChart("chart-stress", [
        { label: "Baseline", data: baseline, color: "#14304a" },
        { label: "Stressed", data: stressed, color: "#b3261e" }
      ], null);
      var n = Math.max(baseline.length, stressed.length);
      var reach = function (arr, i) { return i < arr.length ? arr[i] : null; };
      var rows = [];
      for (var i = 0; i < n; i++) {
        var b = reach(baseline, i), s = reach(stressed, i);
        rows.push([String(i + 1), fmt(b), fmt(s), (b !== null && s !== null) ? fmt(s - b) : "—"]);
      }
      html += tableHtml(["Period", "Baseline closing", "Stressed closing", "Delta"], rows);
    } else {
      drawLineChart("chart-stress", [], null);
      html += "<p class=\"muted\">No baseline/stressed series were returned; raw response below.</p>";
    }
    html += "<details><summary>Raw stress response JSON</summary><pre class=\"output-box\">" + esc(JSON.stringify(res, null, 2)) + "</pre></details>";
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

  function runTransitions() {
    return runAnalysis("transitions", "/api/transitions", function (data) { return data; }, function (r) {
      return tableHtml(["Destination", "Expected count"], Object.entries(r.expected).map(function (pair) {
        return [pair[0], fmt(pair[1])];
      })) + "<p>Retained " + fmt(r.retained) + " · Reconciled " + (r.conserved ? "yes" : "no") + "</p>";
    });
  }

  function runBacktest() {
    return runAnalysis("backtest", "/api/backtest", function (history) {
      var train = $("backtest-train"), horizon = $("backtest-horizon");
      if (!train.checkValidity() || !horizon.checkValidity()) throw new Error("Check the training length and horizon. Both must be positive whole numbers within range.");
      var body = { history: history, min_train: train.valueAsNumber, horizon: horizon.valueAsNumber };
      var season = $("backtest-season");
      if (!season.checkValidity()) throw new Error("Season length must be a positive whole number.");
      if (season.value) body.season = season.valueAsNumber;
      return body;
    }, function (r) {
      var rows = r.rolling_origin.origins.map(function (o) {
        return [o.train_end, o.forecast.join(", "), o.actual.join(", ")];
      });
      return tableHtml(["Pairs", "MAE", "RMSE", "Bias", "MAPE"],
        [[r.n, fmt(r.mae), fmt(r.rmse), fmt(r.bias), percent(r.mape)]]) +
        "<p>Last-value RMSE " + fmt(r.naive.rmse) + " · Skill " + percent(r.out_of_sample.skill_score) + "</p>" +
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
        "<div class=\"result-meta\"><span>Status: <span class=\"pill\">" + esc(humanStatus(res.status || "")) + "</span></span>" +
        "<span>Suppressed groups: <strong>" + fmt(res.suppressed_count) + "</strong></span>" +
        (res.reason ? "<span>" + esc(res.reason) + "</span>" : "") + "</div>" +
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
    var execSub = $("exec-summary-regulatory-sub");
    var execCite = $("exec-reg-citation");
    var warnEl = $("exec-summary-reg-warning");
    var noteEl = $("exec-summary-regulatory-note");
    if (active) {
      var id = packageIdOf(active) || "active";
      var label = regulatoryLabel(active);
      var count = regulatoryTargetCount(active);
      var detail = label || "active";
      if (count !== null) detail += " · " + count + " target entr" + (count === 1 ? "y" : "ies");
      if (indicator) {
        var shortReg = id + (active.version ? " (v" + active.version + ")" : "") + (count !== null ? " · " + count + " targets" : "");
        indicator.innerHTML = '<span class="pill" title="' + esc(detail) + '">Active: ' + esc(shortReg) + "</span>";
      }
      if ($("reg-active-summary")) $("reg-active-summary").textContent = detail;
      if (execEl) {
        execEl.textContent = id;
        if (typeof execEl.setAttribute === "function") execEl.setAttribute("title", detail);
      }
      if (execSub) {
        var metaParts = [];
        if (active.version) metaParts.push("v" + active.version);
        if (count !== null) metaParts.push(count + " target" + (count === 1 ? "" : "s"));
        if (active.jurisdiction) metaParts.push(active.jurisdiction);
        execSub.textContent = metaParts.length ? metaParts.join(" · ") : "Active package";
      }
      if (execCite) {
        var citeText = active.title || label || id;
        execCite.textContent = citeText;
        if (typeof execCite.setAttribute === "function") execCite.setAttribute("title", citeText);
      }
      if (noteEl) noteEl.innerHTML = ' <span class="pill">activated</span>';
      if (warnEl) warnEl.hidden = true;
      var kpiReg = $("kpi-regulatory");
      if (kpiReg) {
        kpiReg.textContent = id;
        if (typeof kpiReg.setAttribute === "function") kpiReg.setAttribute("title", detail);
      }
    } else {
      if (indicator) indicator.innerHTML = '<span class="pill pill-warn">Warning: no regulatory package activated</span>';
      if ($("reg-active-summary")) $("reg-active-summary").textContent = "No regulatory package activated.";
      if (execEl) {
        execEl.textContent = "none activated";
        if (typeof execEl.removeAttribute === "function") execEl.removeAttribute("title");
      }
      if (execSub) execSub.textContent = "Activate a verified package";
      if (execCite) execCite.textContent = "No active regulatory package";
      if (noteEl) noteEl.innerHTML = ' <span class="pill pill-warn">warning</span>';
      if (warnEl) warnEl.hidden = false;
      var kpiRegNone = $("kpi-regulatory");
      if (kpiRegNone) {
        kpiRegNone.textContent = "none";
        if (typeof kpiRegNone.removeAttribute === "function") kpiRegNone.removeAttribute("title");
      }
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
        invalidate("ee");
        setStatus("reg-status", "Activated: " + JSON.stringify(res).slice(0, 300));
        return loadRegulatory();
      }).catch(function (e) {
        invalidate("ee");
        setStatus("reg-status", e.message, true);
        return loadRegulatory();
      });
  }
  function rollbackPackage() {
    setStatus("reg-status", "Rolling back…");
    return postJson("/api/regulatory/rollback", {})
      .then(function (res) {
        invalidate("ee");
        setStatus("reg-status", "Rolled back: " + JSON.stringify(res).slice(0, 300));
        return loadRegulatory();
      }).catch(function (e) {
        invalidate("ee");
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
      if (metric !== $("methodology-select").value) return;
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
      setStatus("data-status", "Selected " + name + ". See Executive overview for forecast status.");
      return selectDataset(data);
    }).catch(function (e) {
      setStatus("data-status", "Dataset load failed: " + e.message, true);
    });
  }
  function loadScenarioList() {
    return api("/api/scenarios").then(function (list) {
      var rows = (list || []).map(function (s) { return [s.name, s.created_at || "—"]; });
      $("kpi-scenarios").textContent = fmt((list || []).length);
      if ($("exec-saved-scenarios")) $("exec-saved-scenarios").textContent = fmt((list || []).length);
      if (!rows.length) {
        $("scenario-list").innerHTML = "<p class=\"muted\">No saved scenarios.</p>";
        return;
      }
      var html = "<table><thead><tr><th>Name</th><th>Created</th><th>Action</th></tr></thead><tbody>";
      (list || []).forEach(function (s) {
        html += "<tr><td>" + esc(s.name) + "</td><td>" + esc(s.created_at || "—") + "</td><td>" +
          '<button type="button" data-load-scenario="' + esc(s.name) + '">Load</button> ' +
          '<button type="button" data-delete-scenario="' + esc(s.name) + '">Delete</button></td></tr>';
      });
      $("scenario-list").innerHTML = html + "</tbody></table>";
    }).catch(function (e) {
      setStatus("data-status", "Scenario list failed: " + e.message, true);
    });
  }
  function capturePlan() {
    var demo = requireDemo();
    if (!state.forecast) throw new Error("Run a valid forecast before saving.");
    var controls = {};
    document.querySelectorAll("#financial input, #scenarios input, #montecarlo input, #sim-distribution, #sim-shock-json").forEach(function (el) {
      controls[el.id] = el.type === "checkbox" ? el.checked : el.value;
    });
    $("scenario-payload").value = JSON.stringify({ format: "equity-insights-plan/1", source: state.source,
      plan: demo.plan, horizon: demo.horizon, salary_by_level: demo.salary_by_level, controls: controls }, null, 2);
    setStatus("data-status", "Enter a unique name and save this plan.");
  }

  async function loadScenario(name) {
    try {
      var row = await api("/api/scenarios/" + encodeURIComponent(name));
      var data = row.payload;
      $("scenario-payload").value = JSON.stringify(data, null, 2);
      $("scenario-name").value = name;
      // Accept legacy format tag so previously saved scenarios remain restorable.
      if (data && (data.format === "equity-insights-plan/1" || data.format === "equitylens-plan/1") && data.source) {
        document.querySelectorAll("#financial input, #scenarios input, #montecarlo input, #sim-distribution, #sim-shock-json").forEach(function (el) {
          if (data.controls && data.controls[el.id] != null) el[el.type === "checkbox" ? "checked" : "value"] = data.controls[el.id];
        });
        await selectDataset(data.source, data);
        if (!state.forecast) throw new Error("Review forecast errors before using this plan.");
        setStatus("data-status", "Restored plan " + name);
      } else setStatus("data-status", "Loaded JSON payload for inspection.");
    } catch (e) { setStatus("data-status", e.message, true); }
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
    if (!window.confirm("Delete saved scenario " + name + "?")) return;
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
        var previous = sel.value;
        sel.innerHTML = "";
        list.forEach(function (d) {
          var n = datasetNameOf(d);
          if (!n) return;
          var opt = document.createElement("option");
          opt.value = n; opt.textContent = n;
          sel.appendChild(opt);
        });
        if (previous && list.some(function (d) { return datasetNameOf(d) === previous; })) sel.value = previous;
        if (!list.length) sel.innerHTML = '<option value="">(none)</option>';
      });
      if (selB && selB.options.length > 1 && selA.value === selB.value) selB.selectedIndex = 1;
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
  async function useDataset(history) {
    var name = $("dataset-a-select").value;
    try {
      if (!name) throw new Error("Choose dataset A.");
      var record = await api("/api/data/datasets/" + encodeURIComponent(name));
      var data = record.payload;
      if (history) {
        if (!data.rows || !data.periods) throw new Error("Choose a movement dataset.");
        if (data.periods.every(function (p) { return /^\d{4}-\d{2}$/.test(p); })) {
          var months = data.periods.map(function (p) { return 12 * Number(p.slice(0, 4)) + Number(p.slice(-2)); });
          if (months.some(function (m, i) { return i && m - months[i - 1] !== months[1] - months[0]; }))
            throw new Error("Uneven reporting intervals. Check missing months before loading history.");
        }
        var byPeriod = new Map(data.periods.map(function (p) { return [p, {opening:0, voluntary_exits:0, involuntary_exits:0, retirements:0, hires:0}]; }));
        var closing = new Map(), levels = new Map();
        data.rows.forEach(function (row) {
          var totals = byPeriod.get(row.period);
          Object.keys(totals).forEach(function (k) { totals[k] += row[k]; });
          closing.set(row.period, (closing.get(row.period) || 0) + row.closing_implied);
          if (!levels.has(row.period)) levels.set(row.period, []);
          levels.get(row.period).push(row.occupational_level);
        });
        if (new Set(Array.from(levels.values(), function (list) { return JSON.stringify(list.sort()); })).size > 1)
          throw new Error("Use comparable levels in every period before pooling.");
        ["turnover", "backtest"].forEach(invalidate);
        $("turnover-input").value = JSON.stringify(Array.from(byPeriod.values()), null, 2);
        $("backtest-input").value = JSON.stringify(data.periods.map(function (p) { return closing.get(p); }));
        var historyLabel = name + " · " + data.periods[0] + " to " + data.periods.at(-1);
        state.historySources = {backtest: historyLabel, turnover: historyLabel};
        setStatus("datasets-status", "Loaded " + historyLabel + ". Review periods before running calibration and backtesting.");
        return;
      }
      if (!Object.values(data.by_level).every(Number.isSafeInteger)) throw new Error("Forecasting requires whole headcounts. Fractional counts were not rounded.");
      await selectDataset({label: "Imported aggregate · " + name, opening_by_level: data.by_level,
        assumptions: {voluntary_turnover_rate: 0, involuntary_turnover_rate: 0, retirement_rate: 0},
        base_recruitment_by_level: {}, salary_by_level: {}});
      setStatus("datasets-status", "Selected " + name + ". Edit the no-change plan in Executive overview.");
    } catch (e) { setStatus("datasets-status", e.message, true); }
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
    var readiness = optionalNumber("succ-readiness"), training = optionalNumber("succ-training-cost");
    if (readiness === null || training === null) throw new Error("Enter readiness and training cost. Use zero explicitly when appropriate.");
    var config = { promotion_readiness_rate: readiness, training_cost_per_promotion: training };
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
        html += tableHtml(["Level", "Opening", "Closing", "Retirements", "Pipeline", "Coverage", "Risk"], levels.map(function (v) {
          return [v.level, fmt(v.opening_headcount), fmt(v.closing_headcount), fmt(v.cumulative_retirements),
            fmt(v.pipeline_capacity), fmt(v.coverage_ratio), v.risk];
        }));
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
      html += "<details><summary>Raw succession response JSON</summary><pre class=\"output-box\">" + esc(JSON.stringify(res, null, 2)) + "</pre></details>";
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
    var revision = revisions.evidence = (revisions.evidence || 0) + 1;
    $("evidence-completeness").textContent = "";
    $("evidence-report").textContent = "";
    setStatus("evidence-status", "Loading evidence…");
    return api("/api/evidence" + (qs ? "?" + qs : "")).then(function (res) {
      if (revision !== revisions.evidence) return;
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
          '<select data-ev-status-input="' + esc(String(id)) + '" aria-label="New status">' +
          Array.from($("ev-filter-status").options).slice(1).map(function (option) {
            return '<option value="' + esc(option.value) + '"' + (option.value === it.status ? " selected" : "") + '>' + esc(option.text) + '</option>';
          }).join("") + "</select>" +
          ' <button type="button" data-ev-set-status="' + esc(String(id)) + '">Set status</button></td><td>' +
          '<input type="text" data-ev-note-input="' + esc(String(id)) + '" placeholder="note" aria-label="Note">' +
          ' <button type="button" data-ev-add-note="' + esc(String(id)) + '">Add note</button></td></tr>';
      });
      $("evidence-list").innerHTML = html + "</tbody></table>";
      setStatus("evidence-status", "Evidence items: " + items.length);
    }).catch(function (e) {
      if (revision !== revisions.evidence) return;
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
      return Promise.all([loadEvidence(), refreshExecutiveEvidence(true)]);
    }).catch(function (e) { setStatus("evidence-status", "Add failed: " + e.message, true); });
  }
  function setEvidenceStatus(id) {
    var input = document.querySelector('[data-ev-status-input="' + id + '"]');
    var status = input ? input.value.trim() : "";
    if (!status) { setStatus("evidence-status", "Enter a status first.", true); return; }
    setStatus("evidence-status", "Updating status…");
    return postJson("/api/evidence/" + encodeURIComponent(id) + "/status", { status: status })
      .then(function () {
        setStatus("evidence-status", "Status updated.");
        return Promise.all([loadEvidence(), refreshExecutiveEvidence(true)]);
      })
      .catch(function (e) { setStatus("evidence-status", "Status update failed: " + e.message, true); });
  }
  function addEvidenceNote(id) {
    var input = document.querySelector('[data-ev-note-input="' + id + '"]');
    var note = input ? input.value.trim() : "";
    if (!note) { setStatus("evidence-status", "Enter a note first.", true); return; }
    setStatus("evidence-status", "Adding note…");
    return postJson("/api/evidence/" + encodeURIComponent(id) + "/notes", { note: note })
      .then(function () {
        setStatus("evidence-status", "Note added.");
        return Promise.all([loadEvidence(), refreshExecutiveEvidence(true)]);
      })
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
    if (!window.confirm("Expire overdue draft and review items?")) return;
    setStatus("evidence-status", "Expiring overdue evidence…");
    return postJson("/api/evidence/expire-overdue", {}).then(function (res) {
      setStatus("evidence-status", "Expired overdue: " + fmt(res && res.expired));
      return Promise.all([loadEvidence(), refreshExecutiveEvidence(true)]);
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
      if (!res.verified) throw new Error("Backup verification failed. Check database status.");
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
      window.location.reload();
    }).catch(function (e) { setStatus("backup-status", "Restore failed: " + e.message, true); });
  }

  var reportKeys = {
    workforce: ["forecast", "financial"], scenario: ["compare"], ee: ["ee"], succession: ["succession"],
    evidence: [], stress: ["stress"], quality: ["backtest", "turnover", "simulate"]
  };
  async function previewReport() {
    clearPreview();
    var revision = reportRevision;
    var kind = $("report-kind").value;
    var keys = kind === "full" ? Object.values(reportKeys).flat() : reportKeys[kind];
    var sections = {}, assumptions = {}, notes = [];
    keys.forEach(function (key) {
      if (!results[key]) return;
      sections[key === "simulate" ? "simulation" : key] = results[key];
      if (runInputs[key]) assumptions[key] = runInputs[key];
    });
    if (kind !== "evidence" && (!Object.keys(sections).length || (kind === "workforce" && !sections.forecast))) {
      return setStatus("exec-status", "Run the selected analysis first. Only completed results can be printed.", true);
    }
    sections.reporting_period = $("report-period").value.trim();
    if (!sections.reporting_period) return setStatus("exec-status", "Enter a reporting period.", true);
    if (Object.keys(assumptions).length) {
      var label = $("kpi-dataset").textContent;
      sections.opening_label = (label.startsWith("Imported aggregate") ? "" : "Synthetic example · ") + label;
      notes.push("Planning source — " + sections.opening_label);
      sections.assumptions_note = JSON.stringify(assumptions, null, 2);
    }
    if (sections.ee) notes.push("EE snapshot — " + ($("ee-representation").value === $("ee-representation").defaultValue ?
      "synthetic example" : "separately entered aggregates"));
    ["backtest", "turnover"].forEach(function (key) {
      var field = $(key + "-input");
      if (sections[key]) notes.push(key + " — " + (field.value === field.defaultValue ? "synthetic example" :
        (state.historySources && state.historySources[key]) || "user-supplied series"));
    });
    setStatus("exec-status", "Preparing report…");
    try {
      if (kind === "evidence" || kind === "full") {
        notes.push("Local evidence register at generation time");
        sections.evidence = await api("/api/evidence/report");
      }
      sections.source_note = notes.join(". ") + ". No empirical validation established.";
      var html = await postJson("/api/reports/" + kind, {sections: sections});
      if (revision !== reportRevision) return;
      $("executive-report-body").innerHTML = html;
      $("btn-exec-print").disabled = false;
      setStatus("exec-status", "Ready to print. Review sources and assumptions below.");
    } catch (e) {
      if (revision === reportRevision) setStatus("exec-status", "Report failed: " + e.message, true);
    }
  }

  // ------------------------------------------------------------ executive summary
  function buildExecutiveReport() {
    clearPreview();
    var revision = reportRevision;
    setStatus("exec-status", "Building executive report…");
    var healthP = api("/api/health").catch(function (e) { return { status: "unavailable", error: e.message }; });
    var dbP = api("/api/db/status").catch(function (e) { return { error: e.message }; });
    var evP = api("/api/evidence/completeness").catch(function (e) { return { error: e.message }; });
    return Promise.all([healthP, dbP, evP]).then(function (parts) {
      var health = parts[0], db = parts[1], ev = parts[2];
      if (revision !== reportRevision) return;
      var html = "<h2>Executive summary</h2><p>Reporting period — " + esc($("report-period").value.trim() || "Not provided") +
        " · Generated " + esc(new Date().toISOString()) + "</p><h3>System</h3>";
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
      html += "<p class=\"muted\">Descriptive planning information only. Check the selected dataset and input assumptions. This report does not determine legal compliance and must not be used for individual selection, ranking, dismissal or proxy inference.</p>";
      $("executive-report-body").innerHTML = html;
      $("btn-exec-print").disabled = false;
      setStatus("exec-status", "Executive report built.");
    }).catch(function (e) { setStatus("exec-status", "Report failed: " + e.message, true); });
  }

  // ------------------------------------------------------------ workspace router (dedicated page views)
  var activeWorkspaceId = null;
  function getActiveSection() {
    if (activeWorkspaceId) {
      var byActive = $(activeWorkspaceId);
      if (byActive) return byActive;
    }
    return typeof document.querySelector === "function"
      ? document.querySelector("main > section:not([hidden])")
      : null;
  }
  function ensureNavLinkVisible(link) {
    if (!link) return;
    var nav = $("sidebar-nav");
    if (!nav || typeof nav.getBoundingClientRect !== "function" || typeof link.getBoundingClientRect !== "function") return;
    if (typeof nav.clientHeight !== "number" || typeof nav.scrollHeight !== "number" || typeof nav.scrollTop !== "number") return;
    if (nav.clientHeight <= 0 || nav.scrollHeight <= nav.clientHeight) return;
    var navRect = nav.getBoundingClientRect();
    var linkRect = link.getBoundingClientRect();
    if (!navRect || !linkRect) return;
    if (typeof navRect.top !== "number" || typeof navRect.bottom !== "number" ||
        typeof linkRect.top !== "number" || typeof linkRect.bottom !== "number") return;
    if (navRect.bottom <= navRect.top || linkRect.bottom <= linkRect.top) return;
    var padding = 6;
    if (linkRect.top < navRect.top) {
      nav.scrollTop = Math.max(0, nav.scrollTop - ((navRect.top + padding) - linkRect.top));
    } else if (linkRect.bottom > navRect.bottom) {
      nav.scrollTop = Math.min(
        nav.scrollHeight - nav.clientHeight,
        nav.scrollTop + (linkRect.bottom - (navRect.bottom - padding))
      );
    }
  }
  function setActiveNavLink(hash) {
    var links = document.querySelectorAll(".section-nav a[href^='#']");
    var activeLink = null;
    links.forEach(function (a) {
      var on = a.getAttribute("href") === hash;
      if (a.classList && typeof a.classList.toggle === "function") a.classList.toggle("active", on);
      if (on && typeof a.setAttribute === "function") a.setAttribute("aria-current", "page");
      else if (typeof a.removeAttribute === "function") a.removeAttribute("aria-current");
      if (on) activeLink = a;
    });
    ensureNavLinkVisible(activeLink);
  }
  function initWorkspaceRouter() {
    var links = document.querySelectorAll(".section-nav a[href^='#']");
    if (!links.length) return;
    var workspaces = {};
    var sectionList = [];
    links.forEach(function (a) {
      var href = a.getAttribute("href");
      if (!href || href.charAt(0) !== "#" || href.length < 2) return;
      var id = href.slice(1);
      var sec = $(id);
      if (!sec) return;
      var labelEl = typeof a.querySelector === "function" ? a.querySelector(".nav-label") : null;
      var label = (a.getAttribute("aria-label") || a.getAttribute("title") || (labelEl ? labelEl.textContent : a.textContent) || id).trim();
      workspaces[id] = { href: href, link: a, section: sec, label: label };
      if (sectionList.indexOf(sec) === -1) sectionList.push(sec);
    });
    if (!sectionList.length) return;
    var mainEl = $("main-content");
    if (mainEl && typeof mainEl.querySelectorAll === "function") {
      mainEl.querySelectorAll(":scope > section").forEach(function (sec) {
        if (sectionList.indexOf(sec) === -1) sectionList.push(sec);
      });
    }
    var defaultHash = workspaces["executive-summary"] ? "#executive-summary" : ("#" + sectionList[0].id);

    function resolveHash(rawHash) {
      if (!rawHash || rawHash === "#") return defaultHash;
      if (rawHash === "#main-content") return null;
      var id = rawHash.charAt(0) === "#" ? rawHash.slice(1) : rawHash;
      return workspaces[id] ? ("#" + id) : defaultHash;
    }

    function focusMainContent() {
      var target = $("main-content");
      if (target && typeof target.focus === "function") target.focus();
    }

    function scheduleActiveRedraw() {
      var active = getActiveSection();
      redrawChartsIn(active);
      if (typeof window !== "undefined" && typeof window.requestAnimationFrame === "function") {
        window.requestAnimationFrame(function () { redrawChartsIn(getActiveSection()); });
      }
    }

    function activateWorkspace(rawHash, options) {
      var opts = options || {};
      var targetHash = resolveHash(rawHash);
      if (targetHash === null) {
        focusMainContent();
        return;
      }
      var targetId = targetHash.slice(1);
      if (opts.fromHistory && targetId === activeWorkspaceId) return;
      activeWorkspaceId = targetId;
      sectionList.forEach(function (sec) {
        var isActive = sec.id === targetId;
        sec.hidden = !isActive;
        if (sec.classList && typeof sec.classList.toggle === "function") {
          sec.classList.toggle("workspace-active", isActive);
        }
      });
      setActiveNavLink(targetHash);
      if (workspaces[targetId] && typeof document.title === "string") {
        document.title = workspaces[targetId].label + " — Equity Insights";
      }
      scheduleActiveRedraw();
      if (opts.scrollTop && typeof window !== "undefined" && typeof window.scrollTo === "function") {
        window.scrollTo(0, 0);
      }
    }

    links.forEach(function (a) {
      a.addEventListener("click", function (ev) {
        if (ev && (ev.button > 0 || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey)) return;
        if (ev && typeof ev.preventDefault === "function") ev.preventDefault();
        var hash = a.getAttribute("href");
        if (typeof window !== "undefined" && window.location && window.location.hash !== hash) {
          if (window.history && typeof window.history.pushState === "function") {
            window.history.pushState(null, "", hash);
          } else {
            window.location.hash = hash;
          }
        }
        activateWorkspace(hash, { scrollTop: true });
      });
    });

    var skipLink = typeof document.querySelector === "function" ? document.querySelector(".skip-link") : null;
    if (skipLink && typeof skipLink.addEventListener === "function") {
      skipLink.addEventListener("click", function (ev) {
        if (ev && typeof ev.preventDefault === "function") ev.preventDefault();
        focusMainContent();
      });
    }

    if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
      var onHistoryChange = function () {
        activateWorkspace(window.location ? window.location.hash : "", { scrollTop: true, fromHistory: true });
      };
      window.addEventListener("popstate", onHistoryChange);
      window.addEventListener("hashchange", onHistoryChange);

      var resizePending = false;
      window.addEventListener("resize", function () {
        if (resizePending) return;
        resizePending = true;
        var run = function () {
          resizePending = false;
          redrawChartsIn(getActiveSection());
        };
        if (typeof window.requestAnimationFrame === "function") window.requestAnimationFrame(run);
        else run();
      });
    }

    var initialHash = (typeof window !== "undefined" && window.location) ? window.location.hash : "";
    activateWorkspace(initialHash, { scrollTop: false, force: true });
  }

  // ------------------------------------------------------------ sidebar toggle & tooltips
  function initSidebarToggle() {
    var shell = $("app-shell");
    var toggle = $("btn-sidebar-toggle");
    var mobileBtn = $("btn-sidebar-mobile");
    var backdrop = $("sidebar-backdrop");
    var tooltip = $("sidebar-tooltip");
    var sidebarNav = $("sidebar-nav");
    if (!shell || !shell.classList) return;

    var describedLink = null;
    function isDesktopCollapsed() {
      return shell.classList.contains("sidebar-collapsed") &&
        (typeof window === "undefined" || !window.innerWidth || window.innerWidth > 900);
    }
    function hideTooltip() {
      if (describedLink && typeof describedLink.removeAttribute === "function") {
        describedLink.removeAttribute("aria-describedby");
      }
      describedLink = null;
      if (tooltip) {
        tooltip.hidden = true;
        tooltip.textContent = "";
      }
    }
    function showTooltip(link) {
      if (!tooltip || !isDesktopCollapsed() || !link || typeof link.getBoundingClientRect !== "function") {
        hideTooltip();
        return;
      }
      var labelEl = typeof link.querySelector === "function" ? link.querySelector(".nav-label") : null;
      var label = (link.getAttribute("aria-label") || link.getAttribute("title") || (labelEl ? labelEl.textContent : link.textContent) || "").trim();
      if (!label) { hideTooltip(); return; }
      if (describedLink && describedLink !== link && typeof describedLink.removeAttribute === "function") {
        describedLink.removeAttribute("aria-describedby");
      }
      var rect = link.getBoundingClientRect();
      var left = Math.round(rect.right + 10);
      var top = Math.round(rect.top + rect.height / 2);
      var vh = (typeof window !== "undefined" && window.innerHeight) ? window.innerHeight : 768;
      if (top < 18) top = 18;
      if (top > vh - 18) top = vh - 18;
      tooltip.textContent = label;
      tooltip.style.left = left + "px";
      tooltip.style.top = top + "px";
      tooltip.hidden = false;
      if (typeof link.setAttribute === "function") link.setAttribute("aria-describedby", tooltip.id);
      describedLink = link;
    }

    function setCollapsed(collapsed) {
      shell.classList.toggle("sidebar-collapsed", collapsed);
      hideTooltip();
      if (toggle) {
        toggle.setAttribute("aria-expanded", String(!collapsed));
        var label = collapsed ? "Expand navigation sidebar" : "Collapse navigation sidebar";
        toggle.setAttribute("aria-label", label);
        toggle.setAttribute("title", collapsed ? "Expand sidebar" : "Collapse sidebar");
      }
      redrawChartsIn(getActiveSection());
      if (typeof window !== "undefined" && typeof window.requestAnimationFrame === "function") {
        window.requestAnimationFrame(function () { redrawChartsIn(getActiveSection()); });
      }
    }
    function setMobileOpen(open) {
      shell.classList.toggle("sidebar-open", open);
      hideTooltip();
      if (mobileBtn) mobileBtn.setAttribute("aria-expanded", String(open));
    }

    if (toggle) {
      toggle.addEventListener("click", function () {
        setCollapsed(!shell.classList.contains("sidebar-collapsed"));
      });
    }
    if (mobileBtn) {
      mobileBtn.addEventListener("click", function () {
        setMobileOpen(!shell.classList.contains("sidebar-open"));
      });
    }
    if (backdrop) {
      backdrop.addEventListener("click", function () { setMobileOpen(false); });
    }
    if (sidebarNav && typeof sidebarNav.addEventListener === "function") {
      sidebarNav.addEventListener("scroll", hideTooltip, { passive: true });
    }
    document.querySelectorAll(".section-nav a").forEach(function (a) {
      a.addEventListener("mouseenter", function () { showTooltip(a); });
      a.addEventListener("focus", function () { showTooltip(a); });
      a.addEventListener("mouseleave", hideTooltip);
      a.addEventListener("blur", hideTooltip);
      a.addEventListener("click", function () {
        hideTooltip();
        if (typeof window !== "undefined" && window.innerWidth <= 900) setMobileOpen(false);
      });
    });
    if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
      window.addEventListener("resize", function () {
        if (!isDesktopCollapsed()) hideTooltip();
      });
    }
    if (typeof document.addEventListener === "function") {
      document.addEventListener("keydown", function (ev) {
        if (ev.key === "Escape") {
          hideTooltip();
          if (shell.classList.contains("sidebar-open")) {
            setMobileOpen(false);
            if (mobileBtn && mobileBtn.focus) mobileBtn.focus();
          }
        }
      });
    }
  }

  // ------------------------------------------------------------ wiring
  function bind(id, fn) {
    var el = $(id);
    if (el) el.addEventListener("click", async function () {
      el.disabled = true;
      try { await fn(); }
      catch (e) {
        var area = el.closest("section").querySelector('[role="status"]');
        setStatus(area ? area.id : "overview-status", e.message, true);
      } finally { el.disabled = false; }
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    bind("btn-plan", applyPlan);
    bind("btn-plan-reset", function () { selectDataset(state.source); });
    bind("btn-capture", capturePlan);
    bind("btn-use-dataset", function () { useDataset(false); });
    bind("btn-use-history", function () { useDataset(true); });
    bind("btn-export", function () {
      var name = $("dataset-a-select").value;
      if (name) window.location.assign("/api/data/datasets/" + encodeURIComponent(name) + "/export");
      else setStatus("datasets-status", "Choose dataset A.", true);
    });
    bind("btn-compare", runCompare);
    bind("btn-feasibility", runFeasibility);
    bind("btn-transitions", runTransitions);
    bind("btn-cancel-sim", function () { if (state.controller) state.controller.abort(); });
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
    bind("btn-preview-report", previewReport);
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
      if (t && t.getAttribute && t.getAttribute("data-load-scenario")) loadScenario(t.getAttribute("data-load-scenario"));
      if (t && t.getAttribute && t.getAttribute("data-activate")) activatePackage(t.getAttribute("data-activate"));
      if (t && t.getAttribute && t.getAttribute("data-delete-scenario")) deleteScenario(t.getAttribute("data-delete-scenario"));
      if (t && t.getAttribute && t.getAttribute("data-restore-filename")) restoreBackup(t.getAttribute("data-restore-filename"));
      if (t && t.getAttribute && t.getAttribute("data-ev-set-status")) setEvidenceStatus(t.getAttribute("data-ev-set-status"));
      if (t && t.getAttribute && t.getAttribute("data-ev-add-note")) addEvidenceNote(t.getAttribute("data-ev-add-note"));
    });

    document.addEventListener("input", function (event) {
      var field = event.target;
      var section = field.closest("section");
      if (!section) return;
      if (section.id === "overview") { state.dirty = true; invalidatePlan(); return; }
      var key = ({scenarios:"compare", montecarlo:"simulate"})[section.id] || section.id;
      if (Object.values(analysisKeys).includes(key)) invalidate(key);
      if (key === "financial") ["stress", "feasibility", "succession"].forEach(invalidate);
      if (state.historySources && field.id === key + "-input") delete state.historySources[key];
      if (key === "executive-report") clearPreview();
      if (key === "datasets") {
        $("datasets-detail").textContent = "";
        $("datasets-compare-result").textContent = "";
      }
      if (key === "import-wizard") {
        ["import-result", "import-issues", "import-quality-warning"].forEach(function (id) { $(id).textContent = ""; });
        setStatus("import-status", "Preview the updated CSV.");
      }
    });
    $("methodology-select").addEventListener("change", loadMethodologyOne);
    $("ev-filter-status").addEventListener("change", loadEvidence);
    $("ev-filter-category").addEventListener("change", loadEvidence);
    drawLineChart("chart-overview", [], null);
    drawBarChart("chart-levels", []);
    drawLineChart("chart-compare", [], null);
    drawLineChart("chart-simulate", [], null, { hideLegend: true });
    drawLineChart("chart-stress", [], null);
    drawExecTrajectoryChart("chart-exec-trajectory", [], []);
    drawExecLevelChart("chart-exec-levels", []);
    initWorkspaceRouter();
    initSidebarToggle();
    // Keep the first forecast ahead of background requests on slow loopback connections.
    var startup = loadDemo();
    var fallback = new Promise(function (resolve) { setTimeout(resolve, 1000); });
    Promise.race([startup, fallback]).then(function () {
      loadScenarioList();
      loadExecutiveSummary();
      loadStressPresets();
      loadEap();
      loadMethodologyList();
      loadRegulatory();
      loadDatasets();
      loadDbStatus();
      loadBackups();
      loadEvidence();
    });
    loadHealth();
    loadDatasetList();
  });
})();
