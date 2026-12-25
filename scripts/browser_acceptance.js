"use strict";
const results = { errors: [], checks: [] };
const logError = console.error.bind(console);
console.error = (...args) => { results.errors.push(args.join(" ")); logError(...args); };
window.addEventListener("error", e => results.errors.push(e.message));
window.addEventListener("unhandledrejection", e => results.errors.push(String(e.reason)));
const byId = id => document.getElementById(id);
const fmt = n => n.toLocaleString(undefined, { maximumFractionDigits: 2 });
const text = id => byId(id).textContent.trim();
const set = (id, value) => {
  byId(id).value = value;
  for (const event of ["input", "change"]) byId(id).dispatchEvent(new Event(event, { bubbles: true }));
};
const click = id => byId(id).click();
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
async function check(label, test) {
  for (let i = 0; i < (label === "opening 352" ? 400 : 120); i++) {
    if (test()) { results.checks.push(label); return; }
    await wait(75);
  }
  results.errors.push(label + " failed: " + text("overview-status") + " " + text("compare-status") + " " + text("kpi-closing"));
}
async function preview(kind, expected) {
  set("report-kind", kind);
  click("btn-preview-report");
  await check("report " + kind + " " + expected, () => {
    const body = byId("executive-report-body");
    return !byId("btn-exec-print").disabled && body.innerText.includes("FY26") &&
      body.innerText.includes(expected) && body.scrollWidth <= body.clientWidth + 1;
  });
}
window.addEventListener("load", async () => {
  try {
    results.viewport = [innerWidth, innerHeight];
    const start = performance.now();
    await check("opening 352", () => text("kpi-opening") === "352" && text("kpi-closing").includes("342"));
    results.openingMs = Math.round(performance.now() - start);
    for (const link of document.querySelectorAll(".section-nav a")) {
      link.click();
      if (!document.querySelector(link.hash)) results.errors.push(link.hash);
    }
    results.initialWidth = document.documentElement.scrollWidth;
    set("sim-n", "20");
    set("sim-seed", "0");
    for (const [button, output] of Object.entries({
      compare: "compare-table", feasibility: "feasibility-result", simulate: "simulate-result",
      stress: "stress-result", financials: "financial-result", ee: "ee-result",
      backtest: "backtest-result", turnover: "turnover-result", succession: "succession-result",
      "exec-report": "executive-report-body", "evidence-completeness": "evidence-completeness"
    })) {
      const before = text(output);
      click("btn-" + button);
      await check(button, () => text(output) && text(output) !== before && !text(output).includes("Running"));
      if (button === "compare") results.compareMs = Math.round(performance.now() - start) - results.openingMs;
    }
    click("btn-transitions");
    await check("retained 53", () => text("transitions-result").includes("Retained 53"));
    set("backtest-input", "[10,20,10,20,10]");
    set("backtest-season", "2");
    click("btn-backtest");
    await check("seasonal skill 1", () => text("backtest-result").includes("Skill 100%"));
    click("sim-sensitivity");
    click("btn-simulate");
    await check("sensitivity", () => text("simulate-result").includes("Mean final change"));
    set("report-period", "FY26");
    for (const [kind, term] of Object.entries({workforce:"Closing total", scenario:"baseline", ee:"Withheld",
      succession:"Succession", evidence:"Total items", stress:"Baseline", quality:"Monte Carlo", full:"Pooled turnover"})) {
      await preview(kind, term);
      const page = await fetch("/reports/" + kind);
      if (!page.ok || !(await page.text()).includes("table-header-group")) results.errors.push("Standalone " + kind);
    }
    set("sim-n", "10000");
    await check("clear printed results", () => !text("executive-report-body") && byId("btn-exec-print").disabled);
    click("btn-simulate");
    click("btn-cancel-sim");
    await check("cancel", () => text("simulate-status").includes("cancelled"));
    click("btn-example");
    await check("snapshot", () => byId("interop-input").value.includes("workforce_snapshot"));
    click("btn-interop");
    await check("contract", () => text("interop-result").includes("Valid contract"));
    set("dataset-select", "small");
    click("btn-dataset");
    await check("switch to 25", () => text("kpi-opening") === "25");
    await check("small forecast", () => text("kpi-closing") !== "—");
    byId("plan-input").closest("details").open = true;
    set("plan-horizon", "2");
    set("plan-input", JSON.stringify({voluntary_turnover_rate:0, involuntary_turnover_rate:0,
      retirement_rate:0, recruitment_by_level:{Unskilled:5}, promotions:[]}));
    await check("invalidated", () => text("kpi-closing") === "—" && !text("simulate-result"));
    click("btn-plan");
    await check("25 + 2 × 5", () => text("kpi-closing") === "35");
    await preview("workforce", "35");
    await check("closing parity", () => [...document.querySelectorAll("#ei-workforce-summary tr")]
      .some(row => row.cells[0].textContent === "Closing total" && row.cells[1].textContent === "35"));
    set("scenario-name","Saved");
    click("btn-capture");
    click("btn-scenario-save");
    await check("saved", () => document.querySelector("[data-load-scenario]"));
    click("btn-plan-reset");
    await check("reset", () => text("kpi-closing") !== "—" && text("kpi-closing") !== "35");
    document.querySelector("[data-load-scenario]").click();
    await check("reload", () => text("kpi-closing") === "35");
    set("import-csv","occupational_level,department,headcount\nUnskilled,Front,18");
    set("import-name","Desk");
    click("btn-import-preview");
    await check("preview", () => text("import-result").includes("18"));
    click("btn-import-commit");
    await check("import", () => byId("dataset-a-select").value === "Desk");
    click("btn-use-dataset");
    await check("imported opening", () => text("kpi-opening") === "18" && text("kpi-closing") === "18");
    set("feas-min-total", "19");
    click("btn-feasibility");
    await check("nonfinancial feasibility", () => text("feasibility-result").includes("infeasible"));
    set("plan-salary", '{"Unskilled":100}');
    set("plan-input", JSON.stringify({voluntary_turnover_rate:0, involuntary_turnover_rate:0,
      retirement_rate:0, recruitment_by_level:{New:2}, promotions:[]}));
    click("btn-plan");
    await check("new level", () => text("kpi-closing") === "20");
    click("btn-financials");
    await check("missing new salary", () => text("financial-status").includes("New") && !text("financial-result"));
    set("plan-salary", '{"Unskilled":100,"New":200}');
    click("btn-plan");
    await check("priced level", () => text("kpi-closing") === "20");
    click("btn-financials");
    await check("priced payroll", () => text("financial-result").replace(/[^0-9]/g,"").includes("2200"));
    set("succ-readiness", "");
    click("btn-succession");
    await check("missing readiness", () => byId("succession-status").classList.contains("error") && !text("succession-result"));
    set("succ-readiness", "0.6");
    click("btn-succession");
    await check("valid readiness", () => text("succession-status").includes("complete"));
    const exported = await (await fetch("/api/data/datasets/Desk/export")).json();
    await check("export", () => exported.total_headcount === 18);
    set("import-kind", "workforce_movements");
    set("import-csv", "period,occupational_level,opening,voluntary_exits,involuntary_exits,retirements,promotions_in,promotions_out,hires\n2026-01,Unskilled,20,2,0,0,0,0,1\n2026-02,Unskilled,19,1,0,0,0,0,2");
    set("import-name", "Months");
    click("btn-import-commit");
    await check("movement import", () => byId("dataset-b-select").value === "Months");
    click("btn-datasets-compare");
    await check("comparison delta 2", () => text("datasets-compare-result").includes('"delta_total": 2'));
    set("dataset-a-select", "Months");
    click("btn-use-history");
    await check("monthly history", () => byId("backtest-input").value === "[19,20]");
    click("btn-turnover");
    await check("3/39 pooled", () => text("turnover-result").includes(fmt(7.69) + "%"));
    await preview("quality", "7.69%");
    await check("history source", () => text("executive-report-body").includes("Months · 2026-01 to 2026-02"));
    set("ev-title", "Synthetic capacity check");
    set("ev-category", "recruitment_constraints");
    click("btn-evidence-add");
    await check("evidence", () => text("evidence-list").includes("Synthetic capacity check"));
    await check("evidence kpi refresh", () => text("exec-summary-evidence") === fmt(11.1) + "%");
    const category = [...byId("ev-filter-category").options].find(o => o.value && o.value !== "recruitment_constraints");
    set("ev-filter-category", category.value);
    await check("empty filter", () => text("evidence-list").includes("No evidence items"));
    set("ev-filter-category", "");
    await check("clear filter", () => text("evidence-list").includes("Synthetic capacity check"));
    set("methodology-select", "representation_gap");
    await check("selected methodology", () => text("methodology-result").includes("workforce_share"));
    click("btn-backup-create");
    await check("backup", () => document.querySelector("[data-restore-filename]"));
    set("ee-sector", "Accommodation and Food Service Activities");
    set("ee-representation", JSON.stringify({"Top Management":{"Designated groups — Male":25, "Remaining":75}}));
    set("ee-date", "2025-04-15");
    click("btn-ee");
    await check("6.4 points", () => text("ee-result").includes(fmt(6.4)));
    await preview("ee", "6.4 pp");
    await preview("full", "Synthetic capacity check");
    await check("imported source", () => text("executive-report-body").includes("Imported aggregate · Desk"));
    set("eap-region","Gauteng");
    await check("Gauteng denominator", () => text("eap-result").includes("Gauteng"));
    if (typeof portfolioChecks === "function") await portfolioChecks();
    document.querySelector("[data-activate]").click();
    await check("activate isolated package", () => text("reg-status").includes("Activated") && !text("ee-result") && !text("executive-report-body"));
    click("btn-reg-rollback");
    await check("rollback isolated package", () => text("reg-status").includes("Rolled back"));
    const navLinks = [...document.querySelectorAll(".section-nav a[href^='#']")];
    if (navLinks.length !== 22) results.errors.push("expected 22 workspace links, got " + navLinks.length);
    const originalHash = window.location.hash;
    results.workspacesChecked = [];
    results.overflow = [];
    for (const link of navLinks) {
      const id = link.getAttribute("href").slice(1);
      const sec = byId(id);
      link.click();
      await new Promise(resolve => requestAnimationFrame(resolve));
      const box = sec ? sec.getBoundingClientRect() : null;
      if (!sec || sec.hidden || !box || box.width <= 0 || box.height <= 0) {
        results.errors.push("workspace not visible: " + id);
        continue;
      }
      results.workspacesChecked.push(id);
      if (document.documentElement.scrollWidth > innerWidth) {
        results.errors.push("doc-overflow " + id + " (" + document.documentElement.scrollWidth + ">" + innerWidth + ")");
      }
      if (sec.scrollWidth > sec.clientWidth + 1) {
        results.overflow.push(id);
        results.errors.push("overflow " + id + " (" + sec.scrollWidth + ">" + sec.clientWidth + ")");
      }
      const clipped = [...document.querySelectorAll("input,select,textarea,button")].filter(el => {
        const rect = el.getBoundingClientRect();
        return rect.width > 0 && rect.height > 0 && (rect.left < -1 || rect.right > innerWidth + 1);
      });
      if (clipped.length) {
        results.errors.push("clipped " + id + ": " + clipped.map(el => el.id || el.tagName).join(","));
      }
    }
    const allSections = [...document.querySelectorAll("main > section")].map(s => s.id);
    const unvisited = allSections.filter(id => !results.workspacesChecked.includes(id));
    if (unvisited.length) results.errors.push("unvisited workspaces: " + unvisited.join(","));
    if (originalHash) {
      const restore = navLinks.find(l => l.getAttribute("href") === originalHash);
      if (restore) restore.click();
    }
    results.width = document.documentElement.scrollWidth;
    if (results.width > innerWidth || innerWidth !== 1366 || innerHeight !== 768) results.errors.push("viewport");
    results.errors.push(...[...document.querySelectorAll(".status-line.error")].map(e => e.textContent));
  } catch (e) { results.errors.push(String(e) + " " + e.stack); }
  await fetch("/result", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(results)});
});
