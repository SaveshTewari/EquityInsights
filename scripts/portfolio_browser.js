// Appended only by the optional isolated portfolio harness.
async function portfolioChecks() {
  const cases = await (await fetch("/validation-cases")).json();
  const fmt = n => n.toLocaleString(undefined, {maximumFractionDigits: 2});
  const cell = (id, col) => document.querySelector("#" + id + " tbody tr")?.cells[col]?.textContent;
  results.panelMs = {};
  set("import-kind", "workforce_movements");
  const header = cases[0].csv.split("\n")[0];
  set("import-csv", header+"\n2025-02-29,Unskilled,1,0,0,0,0,0,0");
  click("btn-import-preview");
  await check("invalid leap day feedback", () => text("import-issues").includes("Invalid calendar"));
  set("import-csv", header+"\n2024-01,Unskilled,1,0,0,0,0,0,0\n2024-03,Unskilled,1,0,0,0,0,0,0");
  click("btn-import-preview");
  await check("month gap warning", () => text("import-issues").includes("Non-consecutive months"));
  let printed = 0;
  window.print = () => { printed++; }; // Verify dispatch without opening a system print dialog.
  for (const id of ["fin-training-cost", "fin-recruit-cost", "fin-onboard-cost", "fin-replacement-cost",
                    "sim-hiring", "sim-volatility"]) set(id, "0");
  set("sim-n", "10");
  set("sim-periods", "1");
  set("compare-periods", "1");
  set("compare-names", "baseline, hiring_freeze");
  if (byId("sim-sensitivity").checked) click("sim-sensitivity");
  for (const c of cases) {
    const start = performance.now();
    const n = c.totals.at(-1);
    async function verify(label, test) {
      await check(c.name + " " + label, test);
      if (results.errors.length) throw Error(label + " " + text("ee-result") + " " + ["import", "datasets", "financial", "simulate", "ee", "exec"]
        .map(id => text(id+"-status")).join(" "));
    }
    set("import-kind", "workforce_movements");
    set("import-csv", c.csv);
    set("import-name", c.name);
    click("btn-import-preview");
    await verify("preview", () => document.querySelectorAll("#import-result tbody tr").length === 360 &&
      text("import-issues").includes("No issues"));
    click("btn-import-commit");
    await verify("import", () => [...byId("dataset-a-select").options].some(o => o.value === c.name));
    set("dataset-a-select", c.name);
    const selected = performance.now();
    click("btn-use-dataset");
    await verify("dashboard", () => text("kpi-opening") === fmt(n) && text("kpi-closing") === fmt(n) &&
      text("kpi-dataset").includes(c.name) && !text("financial-result") && !text("compare-table") &&
      !text("simulate-result") && !text("executive-report-body") &&
      !text("ee-result") && !text("backtest-result") && !text("turnover-result") && !text("transitions-result"));
    const ready = performance.now();
    const levels = JSON.parse(text("dataset-summary")).opening_by_level;
    await verify("levels", () => Object.keys(c.stock).every(k => levels[k] === c.stock[k]));
    click("btn-use-history");
    await verify("60 months", () => byId("backtest-input").value === JSON.stringify(c.totals));
    click("btn-turnover");
    await verify("pooled", () => cell("turnover-result", 0) === fmt(c.exits*100/c.exposure)+"%");
    set("plan-salary", JSON.stringify(c.salary));
    set("plan-input", JSON.stringify({voluntary_turnover_rate:0, involuntary_turnover_rate:0,
      retirement_rate:0, recruitment_by_level:{Unskilled:2}, promotions:[]}));
    click("btn-plan");
    await verify("plan", () => text("kpi-closing") === fmt(n+2));
    set("scenario-name", c.name);
    click("btn-capture");
    click("btn-scenario-save");
    const load = () => document.querySelector('[data-load-scenario="' + c.name + '"]');
    await verify("save", () => load() && !byId("btn-scenario-save").disabled);
    click("btn-plan-reset");
    await verify("reset", () => text("kpi-closing") === fmt(n));
    set("sim-seed", "33");
    load().click();
    await verify("restore", () => text("kpi-closing") === fmt(n+2) &&
      byId("sim-seed").value === "0" && JSON.parse(byId("plan-salary").value)["Unskilled"] === 9500);
    click("btn-financials");
    await verify("pay", () => cell("financial-result", 6) === fmt(c.payroll+19000));
    click("btn-compare");
    await verify("baseline", () => cell("compare-table", 1) === fmt(n*.87+2));
    click("btn-simulate");
    await verify("simulation", () => cell("simulate-result", 2) === fmt(n+2));
    set("ee-sector", c.sector);
    set("ee-date", "2025-12-31");
    set("ee-representation", JSON.stringify(c.ee));
    click("btn-ee");
    const skilled = c.ee["Skilled Technical"]["Designated groups — Male"];
    await verify("representation", () => [...document.querySelectorAll("#ee-result tbody tr")].some(row =>
      row.cells[0].textContent === "Skilled Technical" && row.cells[1].textContent.endsWith("Male") &&
      row.cells[2].textContent === fmt(100*skilled/c.stock["Skilled technical"]) && row.cells[3].textContent === fmt(c.target) &&
      row.cells[4].textContent === fmt(100*skilled/c.stock["Skilled technical"] - c.target)));
    set("report-kind", "workforce");
    set("report-period", "2026-01");
    click("btn-preview-report");
    await verify("report", () => text("executive-report-body").includes(c.name) &&
      [...document.querySelectorAll("#ei-workforce-summary tr")].some(row =>
        row.cells[0].textContent === "Closing total" && row.cells[1].textContent === (n+2).toLocaleString("en-US")));
    const before = printed;
    click("btn-exec-print");
    await verify("print", () => printed === before+1);
    const exported = await (await fetch("/api/data/datasets/"+c.name+"/export")).json();
    await verify("export", () => exported.total_headcount === n);
    results.panelMs[c.name] = [selected-start, ready-selected, performance.now()-start].map(Math.round);
  }
}
