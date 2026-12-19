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
const responses = {
  "/api/backtest": { rolling_origin: { origins: [{ train_end: 2, forecast: [3], actual: [5] }] },
    n: 1, mae: 2, rmse: 2, bias: -2, mape: 0.4, prediction_interval_coverage: {} },
  "/api/calibration/turnover-params": { voluntary_rate: 0.025, warnings: ["insufficient_history"] },
  "/api/interop/validate": { valid: false, errors: ["<invalid>"] }
};
async function fetch(path, options) {
  if (!options) return new Promise(() => {}); // leave unrelated startup requests pending
  calls.push([path, JSON.parse(options.body)]);
  return { ok: true, text: async () => JSON.stringify(responses[path]) };
}
vm.runInNewContext(readFileSync("equitylens/app/static/app.js", "utf8"), { document, fetch, URLSearchParams });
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
