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
