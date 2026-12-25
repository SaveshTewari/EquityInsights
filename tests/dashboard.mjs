// Run with node tests/dashboard.mjs. Exercise actual event bindings offline.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const elements = {};
let ready;
const document = {
  querySelectorAll: () => [],
  addEventListener(name, fn) { if (name === "DOMContentLoaded") ready = fn; },
  getElementById(id) {
    return elements[id] ??= {
      value: "", checkValidity: () => true,
      addEventListener(event, fn) { this[event] = fn; }
    };
  }
};
const get = id => document.getElementById(id);
const calls = [];
const forecasts = [];
const responses = {
  "/api/backtest": { rolling_origin: { origins: [{ train_end: 2, forecast: [3], actual: [5] }] },
    naive: { rmse: 2 }, out_of_sample: { skill_score: 0 }, n: 1, mae: 2, rmse: 2, bias: -2, mape: 0.4, prediction_interval_coverage: {} },
  "/api/calibration/turnover-params": { voluntary_rate: 0.025, warnings: ["insufficient_history"] },
  "/api/interop/validate": { valid: false, errors: ["<invalid>"] }
};
async function fetch(path, options) {
  if (path === "/api/synthetic/hospitality") return { ok: true, text: async () => "{}" };
  if (path === "/api/synthetic/small") return { ok: true, text: async () => JSON.stringify(responses[path]) };
  if (path === "/api/forecast") return new Promise(resolve => forecasts.push(resolve));
  if (!options) return new Promise(() => {}); // leave unrelated startup requests pending
  calls.push([path, JSON.parse(options.body)]);
  return { ok: true, text: async () => JSON.stringify(responses[path]) };
}
vm.runInNewContext(readFileSync("equity_insights/app/static/app.js", "utf8"), { document, fetch, URLSearchParams, AbortController, setTimeout });
get("plan-horizon").valueAsNumber = 1;
ready();
const click = async id => {
  get("btn-" + id).click();
  await new Promise(resolve => setImmediate(resolve));
};
get("ee-representation").value = "{}";
get("ee-threshold").valueAsNumber = 5.5;
await click("ee");
assert.equal(calls.length, 0);
get("backtest-train").valueAsNumber = 2;
get("backtest-horizon").valueAsNumber = 1;
get("backtest-input").value = "[1,3,5]";
await click("backtest");
assert.deepEqual(calls[0], ["/api/backtest", { history: [1,3,5], min_train: 2, horizon: 1 }]);
assert.match(get("backtest-result").innerHTML, /40%/);
get("turnover-input").value = "[]";
await click("turnover");
assert.match(get("turnover-result").innerHTML, /2.5%/);
assert.match(get("turnover-result").innerHTML, /insufficient history/);
get("interop-input").value = "{}";
await click("interop");
assert.match(get("interop-result").innerHTML, /&lt;invalid&gt;/);
get("sim-hiring").valueAsNumber = 0.15;
get("sim-dispersion").valueAsNumber = 2;
get("sim-volatility").valueAsNumber = 0.02;
get("sim-n").valueAsNumber = 10;
get("sim-periods").valueAsNumber = 1;
get("sim-seed").valueAsNumber = 0;
Object.assign(get("sim-target"), { value: "2.5", valueAsNumber: 2.5 });
const before = calls.length;
await click("simulate");
assert.equal(calls.length, before);
Object.assign(get("sim-target"), { value: "0", valueAsNumber: 0 });
await click("simulate");
assert.equal(calls.at(-1)[0], "/api/simulate");
assert.equal(calls.at(-1)[1].target_total, 0);
assert.equal(calls.at(-1)[1].seed, 0);

// A slow initial forecast must never clear a newer dataset's confirmed figures.
assert.equal(forecasts.length, 1);
responses["/api/synthetic/small"] = { label: "Small", opening_by_level: { A: 25 } };
get("dataset-select").value = "small";
for (const key of ["ee", "turnover", "backtest"]) get(key+"-result").textContent = "Prior organisation";
await click("dataset");
for (const key of ["ee", "turnover", "backtest"]) assert.equal(get(key+"-result").textContent, "");
assert.equal(get("backtest-input").value, "[1,3,5]");
assert.equal(forecasts.length, 2);
forecasts[1]({ ok: true, text: async () => JSON.stringify({
  closing_total: 25, records: [], reconciled: true
}) });
await new Promise(resolve => setImmediate(resolve));
assert.equal(get("kpi-closing").textContent, "25");
forecasts[0]({ ok: true, text: async () => JSON.stringify({ closing_total: 342, records: [] }) });
await new Promise(resolve => setImmediate(resolve));
assert.equal(get("kpi-opening").textContent, "25");
assert.equal(get("kpi-closing").textContent, "25");
assert.match(get("overview-status").textContent, /reconciled: true/);

// APP-01 & APP-03: Evidence KPI live refresh, stale response protection, failure handling,
// and consistent locale-aware formatting (dot and comma locales).
{
  const runEvidenceHarness = async (locale) => {
    const els = new Map();
    const docListeners = new Map();
    const getEl = (id) => {
      if (!els.has(id)) {
        const el = {
          id, value: "", valueAsNumber: NaN, textContent: "", innerHTML: "",
          className: "", hidden: false, disabled: false,
          options: [{ value: "", text: "All" }, { value: "draft", text: "Draft" }, { value: "approved", text: "Approved" }],
          checkValidity: () => true,
          setAttribute() {}, removeAttribute() {},
          addEventListener(name, fn) { this["on_" + name] = fn; },
          click() { if (this.on_click) return this.on_click(); },
          closest: () => ({ querySelector: () => null }),
          querySelector: () => null,
          querySelectorAll: () => [],
          getContext: () => ({
            clearRect() {}, beginPath() {}, moveTo() {}, lineTo() {}, stroke() {},
            arc() {}, fill() {}, closePath() {}, fillRect() {},
            fillText(t) { (el._texts ??= []).push(t); },
          }),
          width: 400, height: 220,
        };
        els.set(id, el);
      }
      return els.get(id);
    };
    const evStatusInput = { value: "approved" };
    const evNoteInput = { value: "Checked" };
    const evStatusBtn = { getAttribute: (k) => (k === "data-ev-set-status" ? "42" : null) };
    const evNoteBtn = { getAttribute: (k) => (k === "data-ev-add-note" ? "42" : null) };
    let readyFn;
    const doc = {
      getElementById: getEl,
      querySelector(sel) {
        if (sel === '[data-ev-status-input="42"]') return evStatusInput;
        if (sel === '[data-ev-note-input="42"]') return evNoteInput;
        return null;
      },
      querySelectorAll: () => [],
      addEventListener(name, fn) {
        if (name === "DOMContentLoaded") readyFn = fn;
        if (!docListeners.has(name)) docListeners.set(name, []);
        docListeners.get(name).push(fn);
      },
      dispatch(name, ev) {
        for (const fn of docListeners.get(name) || []) fn(ev);
      },
    };
    const completenessResolvers = [];
    let completenessCallCount = 0;
    let shouldFailCompleteness = false;
    let shouldFailMutation = false;
    const sandboxFetch = async (path, options) => {
      if (path === "/api/evidence/completeness") {
        completenessCallCount++;
        if (shouldFailCompleteness) return { ok: false, status: 503, text: async () => '{"detail":"down"}' };
        return new Promise(resolve => completenessResolvers.push(resolve));
      }
      if (path.startsWith("/api/evidence") && options && options.method === "POST") {
        if (shouldFailMutation) return { ok: false, status: 422, text: async () => '{"detail":"bad"}' };
        return { ok: true, text: async () => JSON.stringify({ id: 42, expired: 1 }) };
      }
      if (path.startsWith("/api/evidence")) {
        return { ok: true, text: async () => JSON.stringify([]) };
      }
      if (path === "/api/synthetic/hospitality") {
        return { ok: true, text: async () => JSON.stringify({ label: "Hospitality", opening_by_level: { Skilled: 1, Other: 8 } }) };
      }
      if (path === "/api/forecast") {
        return { ok: true, text: async () => JSON.stringify({ closing_total: 9, reconciled: true, closing_by_level: { Skilled: 1, Other: 8 }, records: [{ opening_total: 9, closing_total: 9 }] }) };
      }
      return { ok: true, text: async () => JSON.stringify({ status: "ok", exists: true, schema_version: 2, active: null }) };
    };
    const fmtLocale = (n) => new Intl.NumberFormat(locale, { maximumFractionDigits: 2 }).format(n);
    const ctx = {
      document: doc,
      window: { confirm: () => true, addEventListener() {}, location: { hash: "" } },
      fetch: sandboxFetch,
      URLSearchParams,
      AbortController,
      setTimeout: (fn) => { fn(); return 0; },
    };
    // Patch prototype inside sandbox so numeric primitives also format with the test locale.
    const appCode = readFileSync("equity_insights/app/static/app.js", "utf8");
    const wrapped = `Number.prototype.toLocaleString = function (_l, opts) { return new Intl.NumberFormat(${JSON.stringify(locale)}, opts).format(Number(this)); };\n` + appCode;
    vm.runInNewContext(wrapped, { ...ctx, Intl });
    getEl("plan-horizon").valueAsNumber = 1;
    readyFn();
    const tick = () => new Promise(r => setImmediate(r));
    await tick(); await tick(); await tick();

    // Dataset summary & exec level chart shares use locale formatting (1/9 = 11.1%, 8/9 = 88.9%)
    assert.ok(getEl("dataset-summary-human").innerHTML.includes(fmtLocale(11.1) + "%"), `dataset summary share missing ${fmtLocale(11.1)}%`);
    assert.ok(getEl("dataset-summary-human").innerHTML.includes(fmtLocale(88.9) + "%"), `dataset summary share missing ${fmtLocale(88.9)}%`);
    const levelTexts = (getEl("chart-exec-levels")._texts || []).join(" | ");
    assert.ok(levelTexts.includes(fmtLocale(11.1) + "%"), `exec level chart missing ${fmtLocale(11.1)}% in ${levelTexts}`);

    // Initial completeness request is still pending (0/9). Add evidence BEFORE it resolves!
    assert.equal(completenessResolvers.length, 1);
    getEl("ev-title").value = "Evidence A";
    getEl("ev-category").value = "recruitment_constraints";
    getEl("btn-evidence-add").click();
    await tick(); await tick();
    // Mutation must bypass pendingReads and issue a second fresh completeness GET.
    assert.equal(completenessCallCount, 2);
    // Resolve newer post-mutation response (1/9 = 11.1%) FIRST.
    completenessResolvers[1]({ ok: true, text: async () => JSON.stringify({
      coverage_ratio: 1 / 9, total: 1, overdue_review: 0,
      by_category: { recruitment_constraints: 1, b: 0, c: 0, d: 0, e: 0, f: 0, g: 0, h: 0, i: 0 }
    }) });
    await tick(); await tick();
    assert.equal(getEl("exec-summary-evidence").textContent, fmtLocale(11.1) + "%");
    assert.equal(getEl("exec-summary-evidence-sub").textContent, "1/9 categories · 1 item · 0 overdue");

    // Now resolve the STALE initial response (0/9 = 0%) — must NOT overwrite 11.1%!
    completenessResolvers[0]({ ok: true, text: async () => JSON.stringify({
      coverage_ratio: 0, total: 0, overdue_review: 0,
      by_category: { recruitment_constraints: 0, b: 0, c: 0, d: 0, e: 0, f: 0, g: 0, h: 0, i: 0 }
    }) });
    await tick(); await tick();
    assert.equal(getEl("exec-summary-evidence").textContent, fmtLocale(11.1) + "%");

    // Status update triggers refresh
    doc.dispatch("click", { target: evStatusBtn });
    await tick(); await tick();
    assert.equal(completenessCallCount, 3);
    completenessResolvers[2]({ ok: true, text: async () => JSON.stringify({
      coverage_ratio: 2 / 9, total: 2, overdue_review: 0,
      by_category: { recruitment_constraints: 1, b: 1, c: 0, d: 0, e: 0, f: 0, g: 0, h: 0, i: 0 }
    }) });
    await tick(); await tick();
    assert.equal(getEl("exec-summary-evidence").textContent, fmtLocale(22.2) + "%");

    // Note addition triggers refresh
    doc.dispatch("click", { target: evNoteBtn });
    await tick(); await tick();
    assert.equal(completenessCallCount, 4);
    completenessResolvers[3]({ ok: true, text: async () => JSON.stringify({
      coverage_ratio: 2 / 9, total: 2, overdue_review: 1,
      by_category: { recruitment_constraints: 1, b: 1, c: 0, d: 0, e: 0, f: 0, g: 0, h: 0, i: 0 }
    }) });
    await tick(); await tick();
    assert.equal(getEl("exec-summary-evidence-sub").textContent, "2/9 categories · 2 items · 1 overdue");

    // Expire overdue triggers refresh
    getEl("btn-evidence-expire").click();
    await tick(); await tick();
    assert.equal(completenessCallCount, 5);
    completenessResolvers[4]({ ok: true, text: async () => JSON.stringify({
      coverage_ratio: 1 / 9, total: 2, overdue_review: 0,
      by_category: { recruitment_constraints: 1, b: 0, c: 0, d: 0, e: 0, f: 0, g: 0, h: 0, i: 0 }
    }) });
    await tick(); await tick();
    assert.equal(getEl("exec-summary-evidence").textContent, fmtLocale(11.1) + "%");

    // Failed mutation must NOT trigger completeness refresh or alter displayed KPI
    shouldFailMutation = true;
    getEl("btn-evidence-add").click();
    await tick(); await tick();
    assert.equal(completenessCallCount, 5);
    assert.equal(getEl("exec-summary-evidence").textContent, fmtLocale(11.1) + "%");
    shouldFailMutation = false;

    // Failed completeness refresh must show unavailable (never falsely retain old %)
    shouldFailCompleteness = true;
    getEl("btn-evidence-add").click();
    await tick(); await tick();
    assert.equal(completenessCallCount, 6);
    assert.equal(getEl("exec-summary-evidence").textContent, "unavailable");
    assert.equal(getEl("exec-summary-evidence-sub").textContent, "Could not reach evidence endpoint");
  };
  await runEvidenceHarness("en-US");
  await runEvidenceHarness("en-ZA");
}
