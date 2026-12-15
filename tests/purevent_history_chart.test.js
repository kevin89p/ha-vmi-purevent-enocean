const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { test } = require("node:test");
const { runInNewContext } = require("node:vm");

const source = readFileSync(
  join(__dirname, "../custom_components/enocean/purevent_history_chart.js"), "utf8",
);
const { scaleFor, axisTicks, historyPoints, traceHistory, filterLife, filterStatus, formatServiceDuration } = runInNewContext(
  source + "\n({ scaleFor, axisTicks, historyPoints, traceHistory, filterLife, filterStatus, formatServiceDuration });",
  { HTMLElement: class {}, customElements: { get: () => true } },
);

test("temperature uses the nearest ten-degree bounds and supports frost", () => {
  const scale = scaleFor([-7.8, 0, 12.2, 20], false);
  assert.deepEqual({ ...scale }, { min: -10, max: 20, step: 10 });
  assert.deepEqual(Array.from(axisTicks(scale)), [-10, 0, 10, 20]);
  assert.deepEqual({ ...scaleFor([-10], false) }, { min: -20, max: -10, step: 10 });
  assert.deepEqual({ ...scaleFor([19, 21], false) }, { min: 10, max: 30, step: 10 });
});

test("airflow starts at zero and rounds its ceiling to the nearest hundred", () => {
  assert.deepEqual({ ...scaleFor([157, 172], true) }, { min: 0, max: 200, step: 100 });
  assert.deepEqual({ ...scaleFor([0], true) }, { min: 0, max: 100, step: 100 });
  assert.deepEqual({ ...scaleFor([200], true) }, { min: 0, max: 200, step: 100 });
  assert.deepEqual(Array.from(axisTicks(scaleFor([201], true))), [0, 100, 200, 300]);
});

test("negative airflow introduces a gap while negative temperatures stay valid", () => {
  const values = [{ s: "-4.5", lu: 1800 }, { s: "0", lu: 1900 }];
  assert.deepEqual(Array.from(historyPoints(values, "airflow"), (point) => point.value), [null, 0]);
  assert.deepEqual(Array.from(historyPoints(values, "temperature"), (point) => point.value), [-4.5, 0]);
});

test("the outdoor area closes at the lower axis bound on each side of a gap", () => {
  const path = [];
  const context = {
    moveTo: (x, y) => path.push(["move", x, y]),
    lineTo: (x, y) => path.push(["line", x, y]),
    closePath: () => path.push(["close"]),
  };
  traceHistory(context, [
    { time: 0, value: -4 }, { time: 2, value: 1 },
    { time: 4, value: null }, { time: 7, value: -2 },
  ], (time) => time, (value) => 30 - value, 10, { baseline: 40 });
  assert.deepEqual(path, [
    ["move", 0, 34], ["line", 2, 29], ["line", 4, 29],
    ["line", 4, 40], ["line", 0, 40], ["close"],
    ["move", 7, 32], ["line", 10, 32], ["line", 10, 40], ["line", 7, 40], ["close"],
  ]);
});

test("filter life derives its percentage, clogging, weeks and estimated days independently from telemetry", () => {
  assert.deepEqual({ ...filterLife("90", "47", 365) }, { dirt: 90, remaining: 10, weeks: 47, days: 33 });
  assert.deepEqual({ ...filterLife("90", "47", 540) }, { dirt: 90, remaining: 10, weeks: 47, days: 208 });
  assert.deepEqual({ ...filterLife("100", "53", 365) }, { dirt: 100, remaining: 0, weeks: 53, days: 0 });
  assert.deepEqual({ ...filterLife("unavailable", "0", 365) }, { dirt: null, remaining: null, weeks: 0, days: 362 });
  assert.deepEqual({ ...filterLife("0", "unknown", 365) }, { dirt: 0, remaining: 100, weeks: null, days: null });
  assert.deepEqual({ ...filterLife("-1", "256", 365) }, { dirt: null, remaining: null, weeks: null, days: null });
});

test("filter status maps severity thresholds in French and English", () => {
  assert.equal(filterStatus(7, 26, true).level, "critical");
  assert.equal(filterStatus(7, 26, true).label, "À remplacer bientôt");
  assert.equal(filterStatus(25, 120, true).level, "warning");
  assert.equal(filterStatus(25, 120, false).label, "Plan replacement");
  assert.equal(filterStatus(70, 250, true).level, "ok");
  assert.equal(filterStatus(null, 20, true).level, "critical");
  assert.equal(filterStatus(null, 60, true).level, "warning");
  assert.equal(filterStatus(null, null, false).level, "missing");
});

test("operating days become natural whole service durations with localized plurals", () => {
  assert.equal(formatServiceDuration("689.6", true), "1 an, 10 mois et 20 jours");
  assert.equal(formatServiceDuration("761.0", true), "2 ans, 1 mois et 1 jour");
  assert.equal(formatServiceDuration("364", true), "11 mois et 29 jours");
  assert.equal(formatServiceDuration("365.0", true), "1 an");
  assert.equal(formatServiceDuration("0", true), "0 jour");
  assert.equal(formatServiceDuration("0", false), "0 days");
  assert.equal(formatServiceDuration("31", false), "1 month and 1 day");
  assert.equal(formatServiceDuration("unavailable", true), "—");
  assert.equal(formatServiceDuration("-1", true), "—");
});

const setupSource = readFileSync(
  join(__dirname, "../custom_components/enocean/dashboard_setup.js"), "utf8",
);
const { preserveDashboardAppearance } = runInNewContext(
  setupSource + "\n({ preserveDashboardAppearance });",
  { HTMLElement: class {}, customElements: { define: () => {} } },
);

test("dashboard update preserves custom dashboard and per-view theme and background", () => {
  const next = {
    title: "VMI Purevent",
    views: [
      { path: "pilotage", title: "Pilotage", sections: [] },
      { path: "entretien", title: "Entretien", sections: [] },
    ],
  };
  const saved = {
    title: "VMI Purevent",
    background: "linear-gradient(160deg, #081226 0%, #1b1740 45%, #3b1736 100%) fixed",
    views: [
      { path: "pilotage", theme: "meteo_glass", background: "linear-gradient(160deg, #081226 0%, #3b1736 100%)" },
      { path: "entretien", theme: "meteo_glass" },
    ],
  };
  const merged = preserveDashboardAppearance(next, saved);
  assert.equal(merged.background, saved.background);
  assert.equal(merged.views[0].theme, "meteo_glass");
  assert.equal(merged.views[0].background, saved.views[0].background);
  assert.equal(merged.views[1].theme, "meteo_glass");
  assert.equal(merged.views[1].background, undefined);
});
