"""The live dashboard page, served at ``/``: one document with its styles and script inline.

It opens on the catch-up view (what changed since you last looked, what worked, what to look at
next); the graph is one button away. It polls ``/api/state`` every few seconds while it is visible,
and a run's charts poll ``/api/metrics``. It requests nothing but its own server, and it sets every
string the server sends as text, never as HTML: run names, notes and docs are recorded by anyone.
"""

PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Runs</title>
<style>
:root {
  color-scheme: light dark;
  --surface: light-dark(#fafaf9, #171615);
  --surface-raised: light-dark(#f2f1ef, #201f1d);
  --surface-card: light-dark(#ffffff, #292826);
  --ink: light-dark(#1c1b19, #f2f0ed);
  --ink-muted: light-dark(#5b5853, #b3aea7);
  --line: light-dark(#e3e0dc, #383532);
  --line-strong: light-dark(#8a857e, #7f7a73);
  --primary: light-dark(#3e5a7e, #a3b8d6);
  --on-primary: light-dark(#ffffff, #171615);
  --primary-tint: light-dark(#e2e8f0, #2c3747);
  --live: light-dark(#e8462a, #ff7a5c);
  --notice-surface: light-dark(#fff4dc, #3a2e14);
  --notice-ink: light-dark(#6b4500, #ffd98a);
  --space-1: 4px; --space-2: 8px; --space-3: 12px; --space-4: 16px; --space-5: 24px; --space-6: 32px;
  --radius-sm: 10px;
  --radius-md: 14px;
  --font-title: "Instrument Sans", "Inter", system-ui, sans-serif;
  --font-text: "Inter", system-ui, sans-serif;
  --font-code: ui-monospace, "SF Mono", Menlo, monospace;
}
[data-theme=light] { color-scheme: light; }
[data-theme=dark] { color-scheme: dark; }
* { box-sizing: border-box; }
body { margin: 0 auto; max-width: 1240px; padding: var(--space-5); background: var(--surface); color: var(--ink);
  font: 16px/1.5 var(--font-text); }
header { display: flex; justify-content: space-between; align-items: baseline; gap: var(--space-4);
  flex-wrap: wrap; }
h1 { font: 700 34px/1.2 var(--font-title); margin: 0 0 var(--space-4); }
h2 { font: 600 20px/1.3 var(--font-title); margin: 0 0 var(--space-3); overflow-wrap: anywhere; }
h3 { font: 600 16px/1.3 var(--font-title); margin: var(--space-4) 0 var(--space-2); }
code, pre { font-family: var(--font-code); font-size: 13px; overflow-wrap: anywhere; }
.muted { color: var(--ink-muted); font-size: 14px; }
button, .button { min-height: 44px; padding: 0 var(--space-4); border: 1px solid var(--line-strong);
  border-radius: var(--radius-sm); background: var(--surface-card); color: var(--ink);
  font: 600 15px var(--font-title); cursor: pointer; text-decoration: none; display: inline-flex;
  align-items: center; }
button.primary { background: var(--primary); border-color: var(--primary); color: var(--on-primary); }
button[aria-pressed=true] { background: var(--primary-tint); border-color: var(--primary); }
button.link { border: none; background: none; padding: 0; min-height: 0; font: 500 15px var(--font-code);
  color: var(--primary); text-align: left; overflow-wrap: anywhere; }
.bar { display: flex; flex-wrap: wrap; gap: var(--space-3); align-items: center; margin-bottom: var(--space-4); }
input[type=search], select { min-height: 44px; padding: 0 var(--space-3); border: 1px solid var(--line-strong);
  border-radius: var(--radius-sm); background: var(--surface-card); color: var(--ink); font: 15px var(--font-text); }
input[type=search] { flex: 1; min-width: 220px; }
.toggle { display: flex; gap: var(--space-2); align-items: center; min-height: 44px; font: 600 15px var(--font-title); }
.card { padding: var(--space-4) var(--space-5); border: 1px solid var(--line); border-radius: var(--radius-md);
  background: var(--surface-card); margin-bottom: var(--space-4); }
.since { display: flex; justify-content: space-between; align-items: center; gap: var(--space-4);
  flex-wrap: wrap; margin-bottom: var(--space-4); }
.since p { margin: 0; font-size: 16px; color: var(--ink); }
.group-title { font: 600 15px var(--font-title); margin: var(--space-3) 0 var(--space-2); }
.item { display: flex; justify-content: space-between; gap: var(--space-4); padding: var(--space-2) 0;
  border-top: 1px solid var(--line); align-items: center; }
.item:first-of-type { border-top: none; }
.item .text { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.notice { background: var(--notice-surface); color: var(--notice-ink); border-radius: var(--radius-sm);
  padding: 2px var(--space-2); font-size: 14px; align-self: flex-start; }
.live-dot { color: var(--live); font-weight: 600; }
ul.plain { list-style: none; margin: 0; padding: 0; }
.spark { width: 120px; height: 32px; flex: none; }
.spark polyline { fill: none; stroke: var(--primary); stroke-width: 1.5; }
.graph { border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--surface-card);
  overflow: hidden; }
#graph { display: block; width: 100%; max-height: 75vh; cursor: grab; touch-action: none; }
#graph text { font-family: var(--font-text); fill: var(--ink); }
.band { fill: var(--surface-raised); }
.band.worktree { fill: none; stroke: var(--line-strong); stroke-dasharray: 6 4; }
.band-title { font-size: 13px; font-weight: 600; }
.band-place, .column-title { font-size: 12px; fill: var(--ink-muted) !important; }
.edge { stroke: var(--line-strong); stroke-width: 1.2; }
.edge.selected { stroke: var(--primary); stroke-width: 2; }
.node circle { stroke: var(--ink-muted); stroke-width: 1.5; fill: var(--surface-card); cursor: pointer; }
.node.main-checkout circle { fill: var(--ink-muted); }
.node.uncommitted circle { stroke-dasharray: 3 2; }
.node.started circle { stroke: var(--live); stroke-width: 2.5; }
.node.selected circle { stroke: var(--primary); stroke-width: 3; }
.node.main-checkout.selected circle { fill: var(--primary); }
.node text { font-size: 12px; pointer-events: none; paint-order: stroke; stroke: var(--surface-raised);
  stroke-width: 5px; stroke-linejoin: round; }
.node.on-worktree text { stroke: var(--surface-card); }
.node text.detail { font-size: 11px; fill: var(--ink-muted) !important; }
.faded { opacity: 0.18; }
.panel { margin-top: var(--space-4); padding: var(--space-4) var(--space-5); border: 1px solid var(--line);
  border-radius: var(--radius-md); background: var(--surface-card); }
.panel table { border-collapse: collapse; }
.panel th, .panel td { text-align: left; vertical-align: top; padding: var(--space-1) var(--space-4) var(--space-1) 0;
  font-size: 14px; }
.facts th { color: var(--ink-muted); font-weight: 500; white-space: nowrap; }
.scores th { border-bottom: 1px solid var(--line); }
pre { background: var(--surface-raised); padding: var(--space-3); border-radius: var(--radius-sm); overflow: auto; }
summary { cursor: pointer; font: 600 15px var(--font-title); margin-top: var(--space-4); min-height: 44px;
  display: flex; align-items: center; }
.charts { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(480px, 100%), 1fr));
  gap: var(--space-5); }
.chart { margin: 0; }
.chart svg { width: 100%; height: auto; display: block; }
.chart .axis { stroke: var(--line); }
.chart text { font: 13px var(--font-text); fill: var(--ink-muted); }
.chart polyline { fill: none; stroke-width: 2; }
.legend { display: flex; flex-wrap: wrap; gap: var(--space-2) var(--space-4); margin: var(--space-2) 0 0;
  padding: 0; list-style: none; font-size: 14px; }
.legend li { display: flex; align-items: center; gap: var(--space-2); }
.legend svg { width: 28px; height: 8px; }
.empty { padding: var(--space-6); border: 1px solid var(--line); border-radius: var(--radius-md);
  background: var(--surface-card); }
@media (max-width: 720px) {
  body { padding: var(--space-4); }
  .card, .panel { padding: var(--space-3) var(--space-4); }
  .item { flex-direction: column; align-items: flex-start; }
  .charts { grid-template-columns: 1fr; }
}
@media (prefers-reduced-motion: reduce) { * { transition: none !important; animation: none !important; } }
</style>
</head>
<body>
<header><h1>Runs</h1><span id="updated" class="muted" aria-live="polite">Loading…</span></header>
<div class="bar">
  <button id="show-catch-up" type="button" aria-pressed="true">Catch up</button>
  <button id="show-graph" type="button" aria-pressed="false">Graph</button>
  <label class="toggle"><input id="worktrees" type="checkbox"> Include worktrees</label>
</div>
<p id="empty" class="empty" hidden>No runs yet. Launch an experiment with <code>--run</code> and this page fills in.</p>
<section id="catch-up">
  <div class="since">
    <p id="since"></p>
    <button id="caught-up" type="button" class="primary">I'm caught up</button>
  </div>
  <section class="card"><h2>What changed</h2><div id="changed"></div></section>
  <section class="card"><h2>What worked</h2><div id="worked"></div></section>
  <section class="card"><h2>Look at next</h2><ul id="look-at" class="plain"></ul></section>
</section>
<section id="graph-view" hidden>
  <div class="bar">
    <input id="filter" type="search" placeholder="Filter by name" aria-label="Filter by name">
    <select id="experiment" aria-label="Experiment"><option value="">All experiments</option></select>
    <label class="toggle"><input id="float" type="checkbox"> Float</label>
  </div>
  <p id="experiment-info" class="muted"></p>
  <div class="graph"><svg id="graph" role="img" aria-label="Every output and the inputs it used"></svg></div>
  <p class="muted">Filled dot: main checkout · Ring: worktree · Dashed ring: uncommitted code ·
  Highlighted ring: running now · Drag the background to pan, scroll to zoom</p>
</section>
<section id="panel" class="panel" hidden aria-live="polite"></section>
<script>
"use strict";
const POLL_MS = 5000;
const FIRST_VISIT_MS = 24 * 3600 * 1000;
const KEYS = {seen: "repro-dashboard-seen", worktrees: "repro-dashboard-worktrees",
  float: "repro-dashboard-float", view: "repro-dashboard-view"};
const NS = "http://www.w3.org/2000/svg";
const DASHES = ["", "6 3", "2 3", "8 3 2 3"];
const VERDICTS = {
  "better": "better than the baseline",
  "worse": "worse than the baseline",
  "same": "the same as the baseline (within 1%)",
  "not evaluated yet": "not evaluated yet on the goal",
  "no baseline": "its baseline run isn't in the store",
};
// Verdicts that compare against the baseline, so a prediction could have been checked.
const JUDGED = new Set(["better", "worse", "same"]);
const $ = id => document.getElementById(id);

function el(tag, attrs, parent, text) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) node.setAttribute(key, value);
  if (text !== undefined && text !== null) node.textContent = text;
  if (parent) parent.appendChild(node);
  return node;
}
function svgEl(tag, attrs, parent) {
  const node = document.createElementNS(NS, tag);
  for (const [key, value] of Object.entries(attrs || {})) node.setAttribute(key, value);
  if (parent) parent.appendChild(node);
  return node;
}
const pad = n => String(n).padStart(2, "0");
const clock = d => `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
const when = d => `${d.toLocaleDateString(undefined, {weekday: "short"})} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
const shortName = label => label.replace(/^users\/[^/]+\//, "");

let state = null;
let selectedId = null;
let panelKey = "";
let lastOk = null;
const compare = new Set();
const metrics = {};

function since() {
  const seen = localStorage.getItem(KEYS.seen);
  return seen ? new Date(seen) : new Date(Date.now() - FIRST_VISIT_MS);
}

// Times go to the server in UTC, so a browser in another time zone asks about the same instants.
let inFlight = null;

// Poll now unless a poll is already running; either way, resolve when that poll is done.
function poll() {
  if (!inFlight) inFlight = fetchState().finally(() => { inFlight = null; });
  return inFlight;
}

// Poll, then wait POLL_MS after it finishes, so a slow server never has two polls running at once.
async function pollLoop() {
  if (document.visibilityState === "visible") await poll();
  setTimeout(pollLoop, POLL_MS);
}

async function fetchState() {
  const query = `since=${encodeURIComponent(since().toISOString())}&worktrees=${$("worktrees").checked ? 1 : 0}`;
  try {
    const response = await fetch(`/api/state?${query}`, {cache: "no-store"});
    if (!response.ok) {
      $("updated").textContent = `The server couldn't read the stores: ${await response.text()}`;
      await refreshMetrics();
      return;
    }
    state = await response.json();
    lastOk = new Date();
    $("updated").textContent = `Updated ${clock(lastOk)}`;
    render();
  } catch (error) {
    $("updated").textContent = lastOk
      ? `Last updated ${clock(lastOk)}; can't reach the server`
      : "Can't reach the server";
  }
  await refreshMetrics();
}

function nodeById(id) {
  return state ? state.graph.nodes.find(node => node.id === id) : undefined;
}

function render() {
  const empty = state.graph.nodes.length === 0;
  $("empty").hidden = !empty;
  renderCatchUp(state.catch_up);
  graph.update(state.graph);
  if (selectedId && nodeById(selectedId)) renderPanel(nodeById(selectedId));
}

function runButton(label, parent) {
  const button = el("button", {type: "button", class: "link"}, parent, shortName(label));
  button.addEventListener("click", () => openRun(label));
  return button;
}

function renderCatchUp(view) {
  const seen = localStorage.getItem(KEYS.seen);
  const from = new Date(view.since);
  $("since").textContent = seen
    ? `Since you last looked (${when(from)})`
    : `Since ${when(from)}: the last day, on your first visit here`;

  const changed = $("changed");
  changed.replaceChildren();
  if (!view.changed.length) el("p", {class: "muted"}, changed, "Nothing new since then.");
  const groups = new Map();
  for (const change of view.changed) {
    const key = change.experiment || "";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(change);
  }
  for (const [experiment, changes] of groups) {
    const info = state.experiments.find(e => e.slug === experiment);
    const title = experiment ? `${experiment}${info ? ": " + info.summary : ""}` : "No experiment";
    el("p", {class: "group-title"}, changed, title);
    for (const change of changes) {
      const item = el("div", {class: "item"}, changed);
      const text = el("div", {class: "text"}, item);
      runButton(change.label, text);
      const facts = change.state === "started" ? [] : [change.state];
      if (change.code_changed !== null) {
        const config = change.changed_config;
        if (config !== null) {
          facts.push(config.length ? `changed: ${config.join(", ")}` : "same config as the baseline");
        }
        facts.push(change.code_changed ? "code changed" : "same code as the baseline");
      }
      const meta = el("span", {class: "muted"}, text);
      if (change.state === "started") {
        el("span", {class: "live-dot"}, meta, "running now");
        if (facts.length) meta.append(" · ");
      }
      meta.append(facts.join(" · "));
      if (change.state === "started") {
        const spark = svgEl("svg", {class: "spark", viewBox: "0 0 120 32", "data-run": change.label,
          role: "img", "aria-label": "Latest metric so far"}, item);
        drawSpark(spark, change.label);
      }
    }
  }

  const worked = $("worked");
  worked.replaceChildren();
  if (!view.outcomes.length) {
    el("p", {class: "muted"}, worked,
      "No new results to judge. An experiment needs a baseline and a goal in its doc for this.");
  }
  for (const outcome of view.outcomes) {
    const item = el("div", {class: "item"}, worked);
    const text = el("div", {class: "text"}, item);
    runButton(outcome.label, text);
    const info = state.experiments.find(e => e.slug === outcome.experiment);
    const metric = info && info.goal ? info.goal.split(" ")[1] : "goal";
    const parts = [];
    const score = outcome.run_score;
    if (score) parts.push(`${metric} ${score.value.toPrecision(4)} at step ${score.step}`);
    const base = outcome.baseline_score;
    if (base) parts.push(`baseline ${base.value.toPrecision(4)} at step ${base.step}`);
    parts.push(VERDICTS[outcome.verdict] || outcome.verdict);
    if (outcome.expected === null && JUDGED.has(outcome.verdict)) parts.push("no prediction to check");
    el("span", {class: "muted"}, text, parts.join(" · "));
    if (outcome.surprised) el("span", {class: "notice"}, text, `You expected ${outcome.expected}.`);
  }

  const lookAt = $("look-at");
  lookAt.replaceChildren();
  if (!view.look_at.length) el("li", {class: "muted"}, lookAt, "Nothing needs a look right now.");
  for (const item of view.look_at) {
    const row = el("li", {class: "item"}, lookAt);
    const text = el("div", {class: "text"}, row);
    if (item.reason === "log behind") {
      el("span", {}, text, `${item.label} ${item.text}`);
      const info = state.experiments.find(e => e.slug === item.label);
      if (info) el("span", {class: "muted"}, text, `docs/experiments/${item.label}.md in the ${info.source}`);
    } else {
      runButton(item.label, text);
      el("span", {class: "muted"}, text, item.text);
    }
  }
}

function openRun(label) {
  selectedId = label;
  panelKey = "";
  graph.select(label);
  const node = nodeById(label);
  if (node) renderPanel(node);
  refreshMetrics();
  $("panel").scrollIntoView({block: "nearest"});
}

function renderPanel(node) {
  const key = JSON.stringify([node.panel, [...compare]]);
  if (key === panelKey) return;
  panelKey = key;
  const panel = $("panel");
  panel.hidden = false;
  panel.replaceChildren();
  const info = node.panel;
  el("code", {}, el("h2", {}, panel), info.title);

  const actions = el("div", {class: "bar"}, panel);
  const toggle = el("button", {type: "button", "aria-pressed": compare.has(node.id) ? "true" : "false"}, actions,
    compare.has(node.id) ? "Remove from comparison" : "Add to comparison");
  toggle.addEventListener("click", () => {
    if (compare.has(node.id)) compare.delete(node.id); else compare.add(node.id);
    renderPanel(node);
    refreshMetrics();
  });
  const others = [...compare].filter(id => id !== node.id);
  if (others.length) {
    el("span", {class: "muted"}, actions, `Comparing with ${others.length} other run${others.length > 1 ? "s" : ""}`);
    const clear = el("button", {type: "button"}, actions, "Clear comparison");
    clear.addEventListener("click", () => { compare.clear(); renderPanel(node); refreshMetrics(); });
  }
  if (info.wandb_url && info.wandb_url.startsWith("https://")) {
    const link = el("a", {class: "button", target: "_blank", rel: "noopener noreferrer"}, actions, "Open in W&B");
    link.href = info.wandb_url;
  }

  const facts = el("table", {class: "facts"}, panel);
  for (const fact of info.facts) {
    const row = el("tr", {}, facts);
    el("th", {}, row, fact.name);
    const cell = el("td", {}, row);
    if (fact.code) el("code", {}, cell, fact.value); else cell.textContent = fact.value;
  }

  el("h3", {}, panel, "Metrics");
  el("div", {id: "charts", class: "charts"}, panel);
  drawCharts();

  if (info.evaluations) {
    el("h3", {}, panel, "Evaluations");
    const table = el("table", {class: "scores"}, panel);
    const head = el("tr", {}, table);
    for (const name of ["Suite", "Step", ...info.evaluations.metrics]) el("th", {}, head, name);
    for (const row of info.evaluations.rows) {
      const tr = el("tr", {}, table);
      for (const value of [row.suite, String(row.step), ...row.values]) el("td", {}, tr, value);
    }
  }
  if (info.result_yaml) {
    el("h3", {}, panel, "Result");
    el("pre", {}, panel, info.result_yaml);
  }
  if (info.config_yaml) {
    const details = el("details", {}, panel);
    el("summary", {}, details, "Config");
    el("pre", {}, details, info.config_yaml);
  }
}

function chartedRuns() {
  const runs = [];
  if (selectedId) runs.push(selectedId);
  for (const id of compare) if (!runs.includes(id)) runs.push(id);
  return runs;
}

async function refreshMetrics() {
  const live = state ? state.catch_up.changed.filter(c => c.state === "started").map(c => c.label) : [];
  const wanted = [...new Set([...chartedRuns(), ...live])];
  await Promise.all(wanted.map(async label => {
    const node = nodeById(label);
    if (metrics[label] && node && node.state !== "started") return;  // a finished run's metrics don't change
    try {
      const response = await fetch(`/api/metrics?run=${encodeURIComponent(label)}`, {cache: "no-store"});
      metrics[label] = response.ok ? (await response.json()).points : [];
    } catch (error) {
      // Keep what we have; the status line already says the server is unreachable.
    }
  }));
  drawCharts();
  for (const spark of document.querySelectorAll("svg.spark")) drawSpark(spark, spark.getAttribute("data-run"));
}

function series(points, name) {
  return points.filter(p => typeof p.metrics[name] === "number").map(p => [p.step, p.metrics[name]]);
}

function drawSpark(svg, label) {
  svg.replaceChildren();
  const points = metrics[label] || [];
  if (!points.length) return;
  const name = Object.keys(points[points.length - 1].metrics).sort()[0];
  const values = series(points, name);
  if (values.length < 2) return;
  const xs = values.map(v => v[0]), ys = values.map(v => v[1]);
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const sx = x => 2 + (x - x0) / ((x1 - x0) || 1) * 116, sy = y => 30 - (y - y0) / ((y1 - y0) || 1) * 28;
  svgEl("polyline", {points: values.map(([x, y]) => `${sx(x)},${sy(y)}`).join(" ")}, svg);
  svgEl("title", {}, svg).textContent = `${name}: ${ys[ys.length - 1].toPrecision(4)}`;
}

function drawCharts() {
  const box = $("charts");
  if (!box) return;
  box.replaceChildren();
  const runs = chartedRuns().filter(label => (metrics[label] || []).length);
  if (!runs.length) {
    el("p", {class: "muted"}, box, "No metrics tracked yet. A step logs them with track(step, {...}).");
    return;
  }
  const names = [...new Set(runs.flatMap(label => metrics[label].flatMap(p => Object.keys(p.metrics))))].sort();
  for (const name of names) drawChart(box, name, runs);
}

function lineNames(labels) {
  // The last path segment tells runs of one experiment apart; the version breaks a tie.
  const last = labels.map(label => label.split("@")[0].split("/").pop());
  return labels.map((label, i) =>
    last.filter(name => name === last[i]).length > 1 ? `${last[i]}@${label.split("@")[1]}` : last[i]);
}

function drawChart(box, name, runs) {
  const W = 560, H = 260, L = 60, R = 16, T = 12, B = 30;
  const lines = runs.map(label => ({label, values: series(metrics[label], name)})).filter(l => l.values.length);
  if (!lines.length) return;
  const all = lines.flatMap(l => l.values);
  const xs = all.map(v => v[0]), ys = all.map(v => v[1]);
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const sx = x => L + (x - x0) / ((x1 - x0) || 1) * (W - L - R);
  const sy = y => H - B - (y - y0) / ((y1 - y0) || 1) * (H - T - B);
  const figure = el("figure", {class: "chart"}, box);
  el("figcaption", {class: "group-title"}, figure, name);
  const svg = svgEl("svg", {viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `${name} by step`}, figure);
  svgEl("line", {class: "axis", x1: L, y1: H - B, x2: W - R, y2: H - B}, svg);
  svgEl("line", {class: "axis", x1: L, y1: T, x2: L, y2: H - B}, svg);
  const label = (x, y, text, anchor, cls) => {
    const t = svgEl("text", {x, y, "text-anchor": anchor, class: cls || ""}, svg);
    t.textContent = text;
  };
  label(L - 6, sy(y1) + 4, y1.toPrecision(3), "end");
  label(L - 6, sy(y0) + 4, y0.toPrecision(3), "end");
  label(sx(x0), H - 8, String(x0), "middle");
  label(sx(x1), H - 8, String(x1), "middle");
  const legend = el("ul", {class: "legend"}, figure);
  const names = lineNames(lines.map(line => line.label));
  lines.forEach((line, i) => {
    const look = {stroke: i === 0 ? "var(--primary)" : "var(--ink-muted)",
      "stroke-dasharray": DASHES[i % DASHES.length]};
    svgEl("polyline", {points: line.values.map(([x, y]) => `${sx(x)},${sy(y)}`).join(" "), ...look}, svg);
    const item = el("li", {title: line.label}, legend);
    const sample = svgEl("svg", {viewBox: "0 0 28 8", "aria-hidden": "true"}, item);
    svgEl("line", {x1: 0, y1: 4, x2: 28, y2: 4, "stroke-width": 2, ...look}, sample);
    el("span", {}, item, names[i]);
  });
}

const graph = (() => {
  const RADIUS = {data: 9, run: 7, evaluation: 5};
  const svg = $("graph");
  let data = null, nodes = [], edges = [], view = null, signature = "";
  let floating = false, dragged = null, panFrom = null;
  const setView = () => svg.setAttribute("viewBox", `${view.x} ${view.y} ${view.w} ${view.h}`);
  const point = ev => {
    const p = svg.createSVGPoint();
    p.x = ev.clientX; p.y = ev.clientY;
    return p.matrixTransform(svg.getScreenCTM().inverse());
  };
  svg.addEventListener("wheel", ev => {
    if (!view) return;
    ev.preventDefault();
    const p = point(ev), scale = ev.deltaY > 0 ? 1.1 : 1 / 1.1;
    view = {x: p.x - (p.x - view.x) * scale, y: p.y - (p.y - view.y) * scale, w: view.w * scale, h: view.h * scale};
    setView();
  }, {passive: false});
  svg.addEventListener("pointerdown", ev => { panFrom = point(ev); });
  svg.addEventListener("pointermove", ev => {
    if (dragged) {
      const p = point(ev);
      dragged.x = p.x; dragged.y = p.y; dragged.vx = dragged.vy = 0;
      place();
    } else if (panFrom && view) {
      const p = point(ev);
      view.x -= p.x - panFrom.x; view.y -= p.y - panFrom.y;
      setView();
    }
  });
  window.addEventListener("pointerup", () => { dragged = null; panFrom = null; });

  const filter = $("filter"), picker = $("experiment"), info = $("experiment-info"), floatBox = $("float");
  filter.addEventListener("input", () => highlight(null));
  picker.addEventListener("change", () => {
    const exp = data && data.experiments.find(x => x.slug === picker.value);
    info.textContent = exp ? [exp.status, exp.summary].filter(Boolean).join(" · ") : "";
    highlight(null);
  });
  floatBox.addEventListener("change", () => setFloating(floatBox.checked));

  function update(next) {
    const key = JSON.stringify([next.nodes.map(n => [n.id, n.state, n.x, n.y, n.short, n.detail]), next.edges,
      next.groups, next.experiments]);
    data = next;
    if (key === signature) return;
    signature = key;
    rebuild();
  }

  function rebuild() {
    svg.replaceChildren();
    const sameSize = view && view.fullW === data.width && view.fullH === data.height;
    if (!sameSize) view = {x: 0, y: 0, w: data.width, h: data.height, fullW: data.width, fullH: data.height};
    setView();
    svg.style.aspectRatio = `${data.width} / ${data.height}`;
    const defs = svgEl("defs", {}, svg);
    const marker = svgEl("marker", {id: "arrow", viewBox: "0 0 10 10", refX: 10, refY: 5, markerWidth: 7,
      markerHeight: 7, orient: "auto-start-reverse"}, defs);
    svgEl("path", {d: "M0 0L10 5L0 10z", fill: "context-stroke"}, marker);
    const bands = svgEl("g", {}, svg);
    for (const group of data.groups) {
      const worktree = group.place.startsWith("worktree");
      svgEl("rect", {class: "band" + (worktree ? " worktree" : ""), x: 8, y: group.top - 32, rx: 14,
        width: data.width - 16, height: group.height + 18}, bands);
      const title = svgEl("text", {class: "band-title", x: 24, y: group.top + 4}, bands);
      title.textContent = group.branch || "unknown branch";
      svgEl("text", {class: "band-place", x: 24, y: group.top + 20}, bands).textContent = group.place;
    }
    for (const column of data.columns) {
      svgEl("text", {class: "column-title", x: column.x, y: data.height - 12, "text-anchor": "middle"}, bands)
        .textContent = column.title;
    }
    nodes = data.nodes.map(n => ({...n, hx: n.x, hy: n.y, vx: 0, vy: 0}));
    const byId = Object.fromEntries(nodes.map(n => [n.id, n]));
    edges = data.edges.map(e => ({source: byId[e.source], target: byId[e.target]}));
    const edgeLayer = svgEl("g", {}, svg);
    for (const edge of edges) edge.el = svgEl("line", {class: "edge", "marker-end": "url(#arrow)"}, edgeLayer);
    const nodeLayer = svgEl("g", {}, svg);
    for (const node of nodes) {
      node.r = RADIUS[node.kind];
      const onWorktree = node.group.split("|")[1].startsWith("worktree");
      const classes = `node ${node.source.replace(/ /g, "-")} ${node.state}${onWorktree ? " on-worktree" : ""}`;
      node.el = svgEl("g", {class: classes, tabindex: 0}, nodeLayer);
      svgEl("circle", {r: node.r}, node.el);
      const cut = text => (text.length > 44 ? text.slice(0, 43) + "…" : text);
      svgEl("text", {class: "short", x: -node.r, y: -node.r - 7}, node.el).textContent = cut(node.short);
      svgEl("text", {class: "detail", x: -node.r, y: node.r + 15}, node.el).textContent = cut(node.detail);
      svgEl("title", {}, node.el).textContent = node.id;
      node.el.addEventListener("click", () => openRun(node.id));
      node.el.addEventListener("keydown", ev => { if (ev.key === "Enter") openRun(node.id); });
      node.el.addEventListener("mouseenter", () => highlight(node));
      node.el.addEventListener("mouseleave", () => highlight(null));
      node.el.addEventListener("pointerdown", ev => { if (floating) { dragged = node; ev.stopPropagation(); } });
    }
    const chosen = picker.value;
    while (picker.options.length > 1) picker.remove(1);
    for (const exp of data.experiments) el("option", {value: exp.slug}, picker, exp.slug);
    picker.value = data.experiments.some(e => e.slug === chosen) ? chosen : "";
    place();
    highlight(null);
    if (selectedId) select(selectedId);
    if (floating) requestAnimationFrame(step);
  }

  function place() {
    for (const node of nodes) node.el.setAttribute("transform", `translate(${node.x} ${node.y})`);
    for (const e of edges) {
      const dx = e.target.x - e.source.x, dy = e.target.y - e.source.y, d = Math.hypot(dx, dy) || 1;
      e.el.setAttribute("x1", e.source.x + dx / d * e.source.r);
      e.el.setAttribute("y1", e.source.y + dy / d * e.source.r);
      e.el.setAttribute("x2", e.target.x - dx / d * (e.target.r + 2));
      e.el.setAttribute("y2", e.target.y - dy / d * (e.target.r + 2));
    }
  }

  function select(id) {
    for (const n of nodes) n.el.classList.toggle("selected", n.id === id);
    for (const e of edges) e.el.classList.toggle("selected", e.source.id === id || e.target.id === id);
  }

  function matches(node) {
    const query = filter.value.trim().toLowerCase();
    const text = `${node.id} ${node.short} ${node.detail}`.toLowerCase();
    return (!query || text.includes(query)) && (!picker.value || node.experiment === picker.value);
  }
  function highlight(node) {
    const near = new Set();
    if (node) {
      near.add(node);
      for (const e of edges) {
        if (e.source === node) near.add(e.target);
        if (e.target === node) near.add(e.source);
      }
    }
    for (const n of nodes) n.el.classList.toggle("faded", node ? !near.has(n) : !matches(n));
    for (const e of edges) {
      const shown = node ? e.source === node || e.target === node : matches(e.source) && matches(e.target);
      e.el.classList.toggle("faded", !shown);
    }
  }

  function step() {
    if (!floating) return;
    for (const a of nodes) for (const b of nodes) {
      if (a === b) continue;
      const dx = a.x - b.x, dy = a.y - b.y, d2 = dx * dx + dy * dy + 0.01, d = Math.sqrt(d2), f = 600 / d2;
      a.vx += dx / d * f; a.vy += dy / d * f;
    }
    for (const e of edges) {
      const dx = e.target.x - e.source.x, dy = e.target.y - e.source.y, d = Math.hypot(dx, dy) || 1;
      const f = (d - 140) * 0.01;
      e.source.vx += dx / d * f; e.source.vy += dy / d * f;
      e.target.vx -= dx / d * f; e.target.vy -= dy / d * f;
    }
    for (const n of nodes) {
      n.vx += (n.hx - n.x) * 0.01; n.vy += (n.hy - n.y) * 0.01;
      if (n !== dragged) { n.x += n.vx; n.y += n.vy; }
      n.vx *= 0.6; n.vy *= 0.6;
    }
    place();
    requestAnimationFrame(step);
  }
  function setFloating(on) {
    floating = on;
    floatBox.checked = on;
    localStorage.setItem(KEYS.float, on ? "1" : "0");
    if (on) { requestAnimationFrame(step); return; }
    for (const n of nodes) { n.x = n.hx; n.y = n.hy; n.vx = n.vy = 0; }
    place();
  }
  floating = localStorage.getItem(KEYS.float) === "1";
  floatBox.checked = floating;
  return {update, select};
})();

function showView(name) {
  $("catch-up").hidden = name !== "catch-up";
  $("graph-view").hidden = name !== "graph";
  $("show-catch-up").setAttribute("aria-pressed", String(name === "catch-up"));
  $("show-graph").setAttribute("aria-pressed", String(name === "graph"));
  localStorage.setItem(KEYS.view, name);
}
$("show-catch-up").addEventListener("click", () => showView("catch-up"));
$("show-graph").addEventListener("click", () => showView("graph"));
$("caught-up").addEventListener("click", () => {
  localStorage.setItem(KEYS.seen, new Date().toISOString());
  poll();
});
$("worktrees").checked = localStorage.getItem(KEYS.worktrees) === "1";
$("worktrees").addEventListener("change", () => {
  localStorage.setItem(KEYS.worktrees, $("worktrees").checked ? "1" : "0");
  poll();
});
showView(localStorage.getItem(KEYS.view) === "graph" ? "graph" : "catch-up");
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") poll(); });
pollLoop();
</script>
</body>
</html>
"""
