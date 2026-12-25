// Run with node tests/navigation.mjs. Focused offline regression tests for Phase 2 navigation, history, charts, and tooltips.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const html = readFileSync("equity_insights/app/templates/index.html", "utf8");
const css = readFileSync("equity_insights/app/static/app.css", "utf8");
const appJs = readFileSync("equity_insights/app/static/app.js", "utf8");

// ---------------------------------------------------------------------------
// 1. Static template & offline-first invariants
// ---------------------------------------------------------------------------
assert.doesNotMatch(html, /https?:\/\//i, "index.html must stay offline-first");
assert.doesNotMatch(css, /https?:\/\//i, "app.css must stay offline-first");
assert.doesNotMatch(appJs, /https?:\/\//i, "app.js must stay offline-first");
assert.doesNotMatch(html, /cdn/i, "index.html must not reference CDNs");
assert.match(html, /<main id="main-content" class="layout" tabindex="-1">/, "main-content must be focusable for skip link");
assert.match(html, /<div id="sidebar-tooltip" class="sidebar-tooltip" role="tooltip" hidden><\/div>/, "sidebar tooltip must exist outside aside");

// Tooltip must live outside <aside> so sidebar overflow cannot clip it.
const asideEnd = html.indexOf("</aside>");
const tooltipPos = html.indexOf('id="sidebar-tooltip"');
assert.ok(asideEnd > 0 && tooltipPos > asideEnd, "#sidebar-tooltip must be rendered after </aside>");

const navMatch = html.match(/<nav id="sidebar-nav"[\s\S]*?<\/nav>/);
assert.ok(navMatch, "sidebar-nav must exist");
const navLinksMeta = [...navMatch[0].matchAll(/<a href="(#[^"]+)" title="([^"]+)" aria-label="([^"]+)"[^>]*>[\s\S]*?<span class="nav-label">([^<]+)<\/span><\/a>/g)]
  .map(m => ({
    href: m[1],
    id: m[1].slice(1),
    title: m[2].replaceAll("&amp;", "&"),
    ariaLabel: m[3].replaceAll("&amp;", "&"),
    label: m[4].replaceAll("&amp;", "&"),
  }));
assert.equal(navLinksMeta.length, 22, "expected 22 sidebar navigation links");

const mainMatch = html.match(/<main id="main-content"[\s\S]*?<\/main>/);
assert.ok(mainMatch, "main-content must exist");
const sectionIds = [...mainMatch[0].matchAll(/<section id="([^"]+)"/g)].map(m => m[1]);
assert.equal(sectionIds.length, 22, "expected 22 main workspace sections");

for (const meta of navLinksMeta) {
  assert.ok(sectionIds.includes(meta.id), `missing section for ${meta.href}`);
  assert.equal(meta.title, meta.label, `title mismatch for ${meta.href}`);
  assert.equal(meta.ariaLabel, meta.label, `aria-label mismatch for ${meta.href}`);
}
for (const secId of sectionIds) {
  assert.ok(navLinksMeta.some(m => m.id === secId), `section #${secId} has no sidebar link`);
}

// ---------------------------------------------------------------------------
// 2. Minimal DOM/History/Canvas harness to execute the real app.js
// ---------------------------------------------------------------------------
function makeClassList() {
  const set = new Set();
  return {
    add: (...cls) => cls.forEach(c => set.add(c)),
    remove: (...cls) => cls.forEach(c => set.delete(c)),
    contains: c => set.has(c),
    toggle(c, force) {
      const next = force === undefined ? !set.has(c) : Boolean(force);
      if (next) set.add(c); else set.delete(c);
      return next;
    },
    _all: () => [...set],
  };
}

function makeElement(id, tag = "div") {
  const attrs = new Map();
  const listeners = new Map();
  const canvasLog = [];
  const el = {
    id,
    tagName: tag.toUpperCase(),
    value: "",
    valueAsNumber: NaN,
    checked: false,
    textContent: "",
    innerHTML: "",
    hidden: false,
    disabled: false,
    style: {},
    classList: makeClassList(),
    focused: 0,
    width: id.startsWith("chart-") ? 640 : 0,
    height: id.startsWith("chart-") ? 240 : 0,
    _rect: { top: 100, right: 56, height: 32, left: 8 },
    _canvasLog: canvasLog,
    checkValidity: () => true,
    setAttribute(k, v) { attrs.set(k, String(v)); },
    getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
    removeAttribute(k) { attrs.delete(k); },
    addEventListener(name, fn) {
      if (!listeners.has(name)) listeners.set(name, []);
      listeners.get(name).push(fn);
    },
    dispatch(name, ev = {}) {
      for (const fn of listeners.get(name) || []) fn(ev);
    },
    click(ev = {}) {
      let prevented = false;
      const event = {
        button: 0, metaKey: false, ctrlKey: false, shiftKey: false, altKey: false,
        preventDefault() { prevented = true; },
        ...ev,
      };
      this.dispatch("click", event);
      return prevented;
    },
    focus() { this.focused++; this.dispatch("focus", {}); },
    blur() { this.dispatch("blur", {}); },
    getBoundingClientRect() { return this._rect; },
    querySelector: () => null,
    querySelectorAll: () => [],
    closest: () => null,
    getContext() {
      if (!id.startsWith("chart-")) return null;
      return {
        clearRect: (...a) => canvasLog.push(["clearRect", ...a]),
        beginPath: () => {},
        moveTo: () => {},
        lineTo: () => {},
        stroke: () => canvasLog.push(["stroke"]),
        arc: () => {},
        fill: () => canvasLog.push(["fill"]),
        closePath: () => {},
        fillRect: () => canvasLog.push(["fillRect"]),
        fillText: (t) => canvasLog.push(["fillText", t]),
      };
    },
  };
  return el;
}

function bootApp({ initialHash = "", innerWidth = 1366, innerHeight = 768 } = {}) {
  const elements = new Map();
  const get = (id) => {
    if (!elements.has(id)) elements.set(id, makeElement(id));
    return elements.get(id);
  };

  // Build sections and nav links from real template metadata.
  const sections = sectionIds.map(id => {
    const s = get(id);
    s.tagName = "SECTION";
    return s;
  });
  const sectionCanvases = {
    overview: [get("chart-overview"), get("chart-levels")],
    scenarios: [get("chart-compare")],
    montecarlo: [get("chart-simulate")],
    stress: [get("chart-stress")],
  };
  for (const s of sections) {
    s.querySelectorAll = (sel) => sel === "canvas[id]" ? (sectionCanvases[s.id] || []) : [];
  }

  const links = navLinksMeta.map((meta, idx) => {
    const a = makeElement("nav-" + meta.id, "a");
    a.setAttribute("href", meta.href);
    a.setAttribute("title", meta.title);
    a.setAttribute("aria-label", meta.ariaLabel);
    a.textContent = meta.label;
    a._rect = { top: 64 + idx * 24, right: 56, height: 22, left: 8 };
    if (idx === 0) a._rect.top = 2; // test vertical clamping near top
    if (idx === navLinksMeta.length - 1) a._rect.top = innerHeight - 4; // test clamping near bottom
    return a;
  });

  const mainEl = get("main-content");
  mainEl.querySelectorAll = (sel) => sel === ":scope > section" ? sections : [];

  const skipLink = makeElement("skip-link", "a");
  skipLink.setAttribute("href", "#main-content");

  const tooltip = get("sidebar-tooltip");
  tooltip.hidden = true;

  get("app-shell");
  get("btn-sidebar-toggle");
  get("btn-sidebar-mobile");
  get("sidebar-backdrop");
  get("sidebar-nav");
  get("plan-horizon").valueAsNumber = 1;

  const docListeners = new Map();
  let domReady = null;
  const document = {
    title: "Equity Insights — Strategic Workforce Intelligence",
    getElementById: get,
    addEventListener(name, fn) {
      if (name === "DOMContentLoaded") domReady = fn;
      if (!docListeners.has(name)) docListeners.set(name, []);
      docListeners.get(name).push(fn);
    },
    dispatch(name, ev = {}) {
      for (const fn of docListeners.get(name) || []) fn(ev);
    },
    querySelector(sel) {
      if (sel === ".skip-link") return skipLink;
      if (sel === "main > section:not([hidden])") return sections.find(s => !s.hidden) || null;
      return null;
    },
    querySelectorAll(sel) {
      if (sel === ".section-nav a[href^='#']" || sel === ".section-nav a") return links;
      return [];
    },
  };

  const historyStack = [initialHash];
  let historyIndex = 0;
  const winListeners = new Map();
  const scrollCalls = [];
  const rafQueue = [];

  const window = {
    innerWidth,
    innerHeight,
    location: {
      get hash() { return historyStack[historyIndex]; },
      set hash(v) {
        const next = v.startsWith("#") ? v : "#" + v;
        historyStack.splice(historyIndex + 1);
        historyStack.push(next);
        historyIndex = historyStack.length - 1;
        window.dispatch("hashchange");
      },
      assign() {},
      reload() {},
    },
    history: {
      pushState(_state, _title, url) {
        historyStack.splice(historyIndex + 1);
        historyStack.push(url);
        historyIndex = historyStack.length - 1;
      },
      back() {
        assert.ok(historyIndex > 0, "cannot go back past start of history");
        historyIndex--;
        window.dispatch("popstate");
        window.dispatch("hashchange");
      },
      forward() {
        assert.ok(historyIndex < historyStack.length - 1, "cannot go forward past end of history");
        historyIndex++;
        window.dispatch("popstate");
        window.dispatch("hashchange");
      },
    },
    scrollTo(x, y) { scrollCalls.push([x, y]); },
    requestAnimationFrame(fn) { rafQueue.push(fn); },
    addEventListener(name, fn) {
      if (!winListeners.has(name)) winListeners.set(name, []);
      winListeners.get(name).push(fn);
    },
    dispatch(name, ev = {}) {
      for (const fn of winListeners.get(name) || []) fn(ev);
    },
    confirm: () => true,
    print() {},
  };

  const flushRaf = () => {
    while (rafQueue.length) rafQueue.shift()();
  };

  const apiCalls = [];
  async function fetch(path, options) {
    if (options && path === "/api/forecast") {
      apiCalls.push(path);
      return {
        ok: true,
        text: async () => JSON.stringify({
          closing_total: 120,
          reconciled: true,
          closing_by_level: { A: 50, B: 70 },
          records: [{ opening_total: 100, closing_total: 120 }],
        }),
      };
    }
    if (options && path === "/api/simulate") {
      apiCalls.push(path);
      return {
        ok: true,
        text: async () => JSON.stringify({
          deterministic_closing_total: 120,
          n_sims: 10,
          seed: 42,
          periods: [{ closing_total_p5: 110, closing_total_p50: 120, closing_total_p95: 130, mean: 120, std: 5 }],
          methodology: "synthetic",
        }),
      };
    }
    if (path === "/api/synthetic/hospitality") {
      return { ok: true, text: async () => JSON.stringify({ label: "Hospitality", opening_by_level: { A: 40, B: 60 } }) };
    }
    return new Promise(() => {}); // leave unrelated startup requests pending
  }

  vm.runInNewContext(appJs, { document, window, fetch, URLSearchParams, AbortController, setTimeout });
  domReady();
  flushRaf();

  return { get, document, window, sections, links, skipLink, tooltip, historyStack, scrollCalls, flushRaf, apiCalls,
    visibleSections: () => sections.filter(s => !s.hidden).map(s => s.id),
    activeLinks: () => links.filter(l => l.classList.contains("active")).map(l => l.getAttribute("href")),
    ariaCurrentLinks: () => links.filter(l => l.getAttribute("aria-current") === "page").map(l => l.getAttribute("href")),
    historyIndex: () => historyIndex,
    linkById: (id) => links.find(l => l.getAttribute("href") === "#" + id),
  };
}

// ---------------------------------------------------------------------------
// 3. Dedicated workspace switching, direct URL, refresh, and Back/Forward
// ---------------------------------------------------------------------------
{
  const app = bootApp();
  assert.deepEqual(app.visibleSections(), ["executive-summary"]);
  assert.deepEqual(app.activeLinks(), ["#executive-summary"]);
  assert.deepEqual(app.ariaCurrentLinks(), ["#executive-summary"]);
  assert.equal(app.document.title, "Executive summary — Equity Insights");

  // Visit every single sidebar destination
  for (const meta of navLinksMeta) {
    const prevented = app.linkById(meta.id).click();
    assert.equal(prevented, true, `normal click should preventDefault on ${meta.href}`);
    assert.deepEqual(app.visibleSections(), [meta.id], `only ${meta.id} must be visible`);
    assert.deepEqual(app.activeLinks(), [meta.href], `only ${meta.href} must be active`);
    assert.deepEqual(app.ariaCurrentLinks(), [meta.href], `only ${meta.href} must have aria-current="page"`);
    assert.equal(app.document.title, `${meta.label} — Equity Insights`);
    assert.equal(app.window.location.hash, meta.href);
  }
  assert.deepEqual(app.scrollCalls.at(-1), [0, 0]);

  // Clicking the already-active link must not push a duplicate history entry
  const lenBefore = app.historyStack.length;
  app.linkById("executive-report").click();
  assert.equal(app.historyStack.length, lenBefore);

  // Modifier click must not hijack browser open-in-new-tab behavior
  const modPrevented = app.linkById("overview").click({ ctrlKey: true });
  assert.equal(modPrevented, false);
  assert.deepEqual(app.visibleSections(), ["executive-report"]);

  // Skip link focuses main-content without switching workspace or hash
  const skipPrevented = app.skipLink.click();
  assert.equal(skipPrevented, true);
  assert.equal(app.get("main-content").focused, 1);
  assert.deepEqual(app.visibleSections(), ["executive-report"]);
  assert.equal(app.window.location.hash, "#executive-report");

  // Hashchange to #main-content also preserves the active workspace
  app.window.location.hash = "#main-content";
  assert.deepEqual(app.visibleSections(), ["executive-report"]);
  assert.equal(app.get("main-content").focused, 2);
}

// Repeated Back/Forward across multi-step navigation (including back to empty root hash)
{
  const app = bootApp();
  app.linkById("overview").click();
  app.linkById("scenarios").click();
  app.linkById("montecarlo").click();
  app.linkById("stress").click();
  assert.deepEqual(app.visibleSections(), ["stress"]);

  const expected = ["montecarlo", "scenarios", "overview", "executive-summary"];
  for (const id of expected) {
    app.window.history.back();
    assert.deepEqual(app.visibleSections(), [id]);
    assert.deepEqual(app.activeLinks(), ["#" + id]);
    assert.deepEqual(app.ariaCurrentLinks(), ["#" + id]);
  }
  assert.equal(app.window.location.hash, "");

  for (const id of ["overview", "scenarios", "montecarlo", "stress"]) {
    app.window.history.forward();
    assert.deepEqual(app.visibleSections(), [id]);
    assert.deepEqual(app.activeLinks(), ["#" + id]);
    assert.deepEqual(app.ariaCurrentLinks(), ["#" + id]);
  }
  // Repeat backwards and forwards once more
  app.window.history.back();
  assert.deepEqual(app.visibleSections(), ["montecarlo"]);
  app.window.history.forward();
  assert.deepEqual(app.visibleSections(), ["stress"]);
}

// Direct URL load, refresh restore, and unknown hash fallback
{
  const direct = bootApp({ initialHash: "#montecarlo" });
  assert.deepEqual(direct.visibleSections(), ["montecarlo"]);
  assert.deepEqual(direct.activeLinks(), ["#montecarlo"]);
  assert.deepEqual(direct.ariaCurrentLinks(), ["#montecarlo"]);

  // Simulated refresh on current hash
  const refreshed = bootApp({ initialHash: direct.window.location.hash });
  assert.deepEqual(refreshed.visibleSections(), ["montecarlo"]);
  assert.deepEqual(refreshed.activeLinks(), ["#montecarlo"]);

  // Unknown hash falls back to executive-summary with matching active indicator
  const unknown = bootApp({ initialHash: "#unknown-workspace" });
  assert.deepEqual(unknown.visibleSections(), ["executive-summary"]);
  assert.deepEqual(unknown.activeLinks(), ["#executive-summary"]);
  assert.deepEqual(unknown.ariaCurrentLinks(), ["#executive-summary"]);
}

// ---------------------------------------------------------------------------
// 4. State preservation and chart redraw on return / sidebar toggle / resize
// ---------------------------------------------------------------------------
{
  const app = bootApp({ initialHash: "#overview" });
  await new Promise(resolve => setImmediate(resolve));
  await new Promise(resolve => setImmediate(resolve));
  app.flushRaf();

  const overviewChart = app.get("chart-overview");
  const levelsChart = app.get("chart-levels");
  assert.ok(overviewChart._canvasLog.some(e => e[0] === "stroke"), "overview line chart should be drawn");
  assert.ok(levelsChart._canvasLog.some(e => e[0] === "fillRect"), "levels bar chart should be drawn");

  // Preserve inputs & results across workspace switches
  app.get("plan-horizon").value = "3";
  app.get("backtest-input").value = "[10, 20, 30]";
  app.get("sim-n").value = "250";
  app.get("simulate-result").textContent = "Cached simulation result";

  app.linkById("backtest").click();
  app.linkById("evidence").click();
  assert.equal(app.get("plan-horizon").value, "3");
  assert.equal(app.get("backtest-input").value, "[10, 20, 30]");
  assert.equal(app.get("sim-n").value, "250");
  assert.equal(app.get("simulate-result").textContent, "Cached simulation result");

  // Returning to overview redraws its charts
  const beforeReturn = overviewChart._canvasLog.length;
  app.linkById("overview").click();
  app.flushRaf();
  assert.ok(overviewChart._canvasLog.length > beforeReturn, "returning to overview must redraw chart");

  // Toggling sidebar collapse and expand redraws active workspace chart
  const beforeCollapse = overviewChart._canvasLog.length;
  app.get("btn-sidebar-toggle").click();
  app.flushRaf();
  assert.equal(app.get("app-shell").classList.contains("sidebar-collapsed"), true);
  assert.ok(overviewChart._canvasLog.length > beforeCollapse, "collapsing sidebar must redraw active chart");

  const beforeExpand = overviewChart._canvasLog.length;
  app.get("btn-sidebar-toggle").click();
  app.flushRaf();
  assert.equal(app.get("app-shell").classList.contains("sidebar-collapsed"), false);
  assert.ok(overviewChart._canvasLog.length > beforeExpand, "expanding sidebar must redraw active chart");

  // Window resize redraws active workspace chart
  const beforeResize = overviewChart._canvasLog.length;
  app.window.dispatch("resize");
  app.flushRaf();
  assert.ok(overviewChart._canvasLog.length > beforeResize, "window resize must redraw active chart");
}

// ---------------------------------------------------------------------------
// 5. Accessible tooltips for collapsed sidebar navigation icons
// ---------------------------------------------------------------------------
{
  const app = bootApp();
  const shell = app.get("app-shell");
  const tooltip = app.tooltip;
  const first = app.linkById("executive-summary");
  const mid = app.linkById("montecarlo");
  const last = app.linkById("executive-report");

  // Expanded desktop sidebar: tooltip stays hidden
  mid.dispatch("mouseenter");
  assert.equal(tooltip.hidden, true);
  assert.equal(mid.getAttribute("aria-describedby"), null);

  // Collapse desktop sidebar
  app.get("btn-sidebar-toggle").click();
  assert.equal(shell.classList.contains("sidebar-collapsed"), true);

  // Hover displays tooltip positioned right of icon with aria-describedby
  mid.dispatch("mouseenter");
  assert.equal(tooltip.hidden, false);
  assert.equal(tooltip.textContent, "Monte Carlo");
  assert.equal(tooltip.style.left, "66px");
  assert.equal(mid.getAttribute("aria-describedby"), "sidebar-tooltip");

  // Mouseleave hides tooltip and cleans up aria-describedby
  mid.dispatch("mouseleave");
  assert.equal(tooltip.hidden, true);
  assert.equal(mid.getAttribute("aria-describedby"), null);

  // Keyboard focus shows tooltip; vertical position clamps near top & bottom edges
  first.focus();
  assert.equal(tooltip.hidden, false);
  assert.equal(tooltip.textContent, "Executive summary");
  assert.equal(tooltip.style.top, "18px");
  assert.equal(first.getAttribute("aria-describedby"), "sidebar-tooltip");

  first.blur();
  assert.equal(tooltip.hidden, true);

  last.focus();
  assert.equal(tooltip.hidden, false);
  assert.equal(tooltip.style.top, "750px"); // 768 - 18

  // Escape dismisses tooltip
  app.document.dispatch("keydown", { key: "Escape" });
  assert.equal(tooltip.hidden, true);
  assert.equal(last.getAttribute("aria-describedby"), null);

  // Scrolling sidebar hides tooltip
  mid.dispatch("mouseenter");
  assert.equal(tooltip.hidden, false);
  app.get("sidebar-nav").dispatch("scroll");
  assert.equal(tooltip.hidden, true);

  // Resizing to mobile width hides tooltip
  mid.dispatch("mouseenter");
  assert.equal(tooltip.hidden, false);
  app.window.innerWidth = 800;
  app.window.dispatch("resize");
  assert.equal(tooltip.hidden, true);
  mid.dispatch("mouseenter");
  assert.equal(tooltip.hidden, true, "mobile drawer must not display collapsed rail tooltip");

  // Back to desktop collapsed, then expanding hides tooltip
  app.window.innerWidth = 1366;
  mid.dispatch("mouseenter");
  assert.equal(tooltip.hidden, false);
  app.get("btn-sidebar-toggle").click();
  assert.equal(tooltip.hidden, true);
  assert.equal(mid.getAttribute("aria-describedby"), null);
}

// ---------------------------------------------------------------------------
// 6. Phase 4/5 analytical workspace refinement & interaction regressions
// ---------------------------------------------------------------------------
{
  // Monte Carlo shock JSON sits inside an expandable <details> disclosure
  const mcMatch = html.match(/<section id="montecarlo"[\s\S]*?<\/section>/);
  assert.ok(mcMatch, "montecarlo section must exist");
  const detailsMatch = mcMatch[0].match(/<details>[\s\S]*?<\/details>/);
  assert.ok(detailsMatch && detailsMatch[0].includes('id="sim-shock-json"'), "#sim-shock-json must live inside <details>");
  assert.doesNotMatch(mcMatch[0], /legend-p5|legend-p95/, "Monte Carlo must not repeat duplicate P5/P95 swatches");

  // Data Management keeps raw JSON inside <details> alongside human summary container
  const dataMatch = html.match(/<section id="data"[\s\S]*?<\/section>/);
  assert.ok(dataMatch, "data section must exist");
  assert.ok(dataMatch[0].includes('id="dataset-summary-human"'), "human dataset summary container must exist");
  assert.match(dataMatch[0], /<details>[\s\S]*id="dataset-summary"[\s\S]*<\/details>/, "#dataset-summary raw JSON must live inside <details>");

  // Regulatory Update Centre keeps raw active JSON inside <details>
  const regMatch = html.match(/<section id="regulatory"[\s\S]*?<\/section>/);
  assert.ok(regMatch, "regulatory section must exist");
  assert.match(regMatch[0], /<details>[\s\S]*id="reg-active"[\s\S]*<\/details>/, "#reg-active raw JSON must live inside <details>");

  // Stress Testing keeps JSON override inside <details>
  const stressMatch = html.match(/<section id="stress"[\s\S]*?<\/section>/);
  assert.ok(stressMatch, "stress section must exist");
  assert.match(stressMatch[0], /<details>[\s\S]*id="stress-json"[\s\S]*<\/details>/, "#stress-json override must live inside <details>");

  // Overview KPI grid uses compact 3-column truncated layout class
  const ovMatch = html.match(/<section id="overview"[\s\S]*?<\/section>/);
  assert.ok(ovMatch && ovMatch[0].includes("overview-kpi-grid"), "#overview must use overview-kpi-grid");

  // Empty .output-box must not display as a dark bar
  assert.match(css, /\.output-box:empty\s*\{[^}]*display:\s*none/, ".output-box:empty must stay hidden");

  // Health badge must not duplicate the version shown in .topbar-version
  assert.doesNotMatch(appJs, /badge\.textContent\s*=\s*"● "\s*\+\s*\(h\.status \|\| "ok"\)\s*\+\s*" · v"/, "health badge must not duplicate topbar version");
}

// ---------------------------------------------------------------------------
// 7. APP-02: Active sidebar item visibility inside scrollable #sidebar-nav
// ---------------------------------------------------------------------------
{
  const app = bootApp({ innerWidth: 1366, innerHeight: 700 });
  const nav = app.get("sidebar-nav");
  // Simulate a 700px-tall viewport where the 22 links overflow the sidebar container.
  nav.clientHeight = 520;
  nav.scrollHeight = 820;
  nav.scrollTop = 0;
  nav.getBoundingClientRect = () => ({ top: 60, bottom: 580, height: 520, left: 0, right: 276 });

  const linkHeight = 32;
  app.links.forEach((link, idx) => {
    const absTop = idx * 36;
    link.getBoundingClientRect = () => ({
      top: 60 + absTop - nav.scrollTop,
      bottom: 60 + absTop + linkHeight - nav.scrollTop,
      height: linkHeight,
      left: 8,
      right: 268,
    });
  });

  const scrollsBefore = app.scrollCalls.length;
  // Activating the bottom link (Executive Report) must scroll #sidebar-nav down without touching window scroll.
  app.linkById("executive-report").click();
  const reportRect = app.linkById("executive-report").getBoundingClientRect();
  assert.ok(nav.scrollTop > 0, "sidebar nav must scroll down to reveal Executive Report");
  assert.ok(reportRect.bottom <= 580, `Executive Report bottom (${reportRect.bottom}) must be within sidebar bottom (580)`);
  assert.ok(reportRect.top >= 60, `Executive Report top (${reportRect.top}) must be within sidebar top (60)`);
  assert.equal(app.linkById("executive-report").getAttribute("aria-current"), "page");

  // Switching to an item that is already visible must NOT jump nav.scrollTop.
  const settledScrollTop = nav.scrollTop;
  const visibleMid = app.linkById("evidence");
  const visibleMidRect = visibleMid.getBoundingClientRect();
  assert.ok(visibleMidRect.top >= 60 && visibleMidRect.bottom <= 580, "precondition: evidence link is visible");
  visibleMid.click();
  assert.equal(nav.scrollTop, settledScrollTop, "already-visible item must not cause unnecessary scroll jump");

  // Activating the top link (Executive summary) must scroll #sidebar-nav back up to show it.
  app.linkById("executive-summary").click();
  const topRect = app.linkById("executive-summary").getBoundingClientRect();
  assert.equal(nav.scrollTop, 0, "sidebar nav must clamp cleanly to 0 for top item");
  assert.ok(topRect.top >= 60 && topRect.bottom <= 580, "Executive summary must be visible in sidebar");

  // Window scroll only comes from workspace router scrollTop:true (not sidebar scrolling).
  // Verify direct hash load with scrollTop:false does ZERO window scrolling even when sidebar scrolls.
  const directShort = bootApp({ initialHash: "#executive-report", innerWidth: 1366, innerHeight: 700 });
  const dNav = directShort.get("sidebar-nav");
  assert.equal(directShort.scrollCalls.length, 0, "direct load must not scroll window");
  assert.ok(app.scrollCalls.length > scrollsBefore, "normal nav click retains expected main-content scroll reset");
  // Also test direct load after configuring overflowing sidebar geometry (popstate/hashchange path without scroll jump).
  dNav.clientHeight = 520;
  dNav.scrollHeight = 820;
  dNav.scrollTop = 0;
  dNav.getBoundingClientRect = () => ({ top: 60, bottom: 580, height: 520, left: 0, right: 276 });
  directShort.links.forEach((link, idx) => {
    const absTop = idx * 36;
    link.getBoundingClientRect = () => ({
      top: 60 + absTop - dNav.scrollTop,
      bottom: 60 + absTop + linkHeight - dNav.scrollTop,
      height: linkHeight,
      left: 8,
      right: 268,
    });
  });
  directShort.get("btn-sidebar-toggle").click(); // collapsed desktop mode
  directShort.linkById("executive-report").click();
  assert.equal(directShort.get("app-shell").classList.contains("sidebar-collapsed"), true);
  // Already on executive-report, verify via history back & forward that collapsed item becomes visible
  directShort.linkById("executive-summary").click();
  assert.equal(dNav.scrollTop, 0);
  directShort.window.history.back();
  const collapsedRect = directShort.linkById("executive-report").getBoundingClientRect();
  assert.ok(dNav.scrollTop > 0, "collapsed sidebar nav must also scroll active item into view on history navigation");
  assert.ok(collapsedRect.top >= 60 && collapsedRect.bottom <= 580, "active collapsed icon must be visible");
}

console.log("navigation.mjs OK (22 workspaces, history, refresh, skip-link, chart redraw, tooltips, phase4-5 contracts, sidebar visibility)");
