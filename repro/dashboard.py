"""The dashboard: every output under the prefix as a directed graph, in one self-contained HTML page.

    uv run python -m repro.dashboard [--prefix P]

The launcher rewrites ``{prefix}/dashboard.html`` after every ``--run``, so opening that file shows
the latest state; this command writes it on demand. The page reads only what the runner records
beside each output (``.artifact.json`` and the status file) and makes no network request.

An arrow runs from each recorded input to the output that used it, so the graph flows left to right:
data, training runs, evaluations. Outputs are grouped by where their code came from, a branch in the
main checkout or in a linked worktree, and each group is a band. The layout is computed here and is
still by default; the page's "Float" checkbox lets a force layout move it. Clicking a node shows what
the record says about it, including a training run's evaluation scores.
"""

import html
import json
import os
import re
import tempfile
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path, PurePosixPath

import click
import yaml

from repro import settings
from repro.docs import DOCS_DIR, Kind, read_docs
from repro.evaluation.contract import EvalResult
from repro.execution.artifact import ArtifactRecord, result_type_name
from repro.experiment.run_refs import Run, collect_runs
from repro.git import read_git
from repro.provenance import Provenance

DASHBOARD_FILENAME = "dashboard.html"
USER_NAMESPACE = re.compile(r"^users/[^/]+/")
# Layout, in SVG units: the band labels' gutter, a column's width, a row's height, and the gap
# between bands.
LEFT = 190
COLUMN = 300
ROW = 40
BAND_GAP = 34
TOP = 34
BOTTOM = 40
COLUMN_TITLES = {"data": "Data", "run": "Training runs", "evaluation": "Evaluations"}


class NodeKind(StrEnum):
    DATA = "data"
    RUN = "run"
    EVALUATION = "evaluation"


class CodeSource(StrEnum):
    """Where an output's code came from, which the node's shape shows."""

    MAIN_CHECKOUT = "main checkout"
    WORKTREE = "worktree"
    UNCOMMITTED = "uncommitted"
    UNKNOWN = "unknown code"


@dataclass(frozen=True)
class Node:
    id: str
    """The output's ``name@version``."""
    short: str
    """What the graph prints beside the node."""
    kind: NodeKind
    state: str
    group: str
    source: CodeSource
    experiment: str | None
    when: str
    x: float
    y: float
    panel_html: str
    """The detail panel, rendered and escaped here."""


@dataclass(frozen=True)
class Edge:
    source: str
    target: str


@dataclass(frozen=True)
class Group:
    """One band: the outputs built from one branch in one place (the main checkout or a worktree)."""

    key: str
    branch: str
    place: str
    top: float
    height: float


@dataclass(frozen=True)
class Column:
    x: float
    title: str


@dataclass(frozen=True)
class ExperimentInfo:
    slug: str
    summary: str
    status: str | None


@dataclass(frozen=True)
class DashboardData:
    nodes: tuple[Node, ...]
    edges: tuple[Edge, ...]
    groups: tuple[Group, ...]
    columns: tuple[Column, ...]
    experiments: tuple[ExperimentInfo, ...]
    width: float
    height: float


def _provenance(run: Run) -> Provenance | None:
    return run.record.provenance if run.record is not None else None


def _kind(record: ArtifactRecord | None) -> NodeKind:
    if record is not None and record.result_type == result_type_name(EvalResult):
        return NodeKind.EVALUATION
    return NodeKind.RUN if record is not None and record.deps else NodeKind.DATA


def _source(provenance: Provenance | None) -> CodeSource:
    if provenance is None or not provenance.base_commit:
        return CodeSource.UNKNOWN
    if provenance.dirty:
        return CodeSource.UNCOMMITTED
    return CodeSource.WORKTREE if provenance.worktree else CodeSource.MAIN_CHECKOUT


def _place(provenance: Provenance | None) -> tuple[str, str]:
    """The (branch, place) of a group."""
    if provenance is None or not provenance.base_commit:
        return "", CodeSource.UNKNOWN.value
    branch = provenance.branch or "detached"
    if provenance.worktree:
        return branch, f"worktree ../{PurePosixPath(provenance.worktree).name}"
    return branch, CodeSource.MAIN_CHECKOUT.value


def _group_order(group: tuple[str, str]) -> tuple[int, str, str]:
    branch, place = group
    rank = 0 if place == CodeSource.MAIN_CHECKOUT.value else 2 if place == CodeSource.UNKNOWN.value else 1
    return rank, place, branch


def _eval_result(run: Run) -> EvalResult | None:
    """The evaluation an output records, or ``None`` for any other output."""
    record = run.record
    if record is None or record.result_type != result_type_name(EvalResult) or not record.result:
        return None
    return EvalResult.model_validate({**record.result, "path": run.path})


def _short(run: Run, evaluation: EvalResult | None) -> str:
    if evaluation is None:
        return USER_NAMESPACE.sub("", run.label)
    score = ""
    if evaluation.metrics:
        metric, value = min(evaluation.metrics.items())
        score = f" · {metric} {value:.4g}"
    return f"{evaluation.suite} step {evaluation.step}{score}"


def _depths(runs: Sequence[Run], labels: set[str]) -> dict[str, int]:
    """Each output's column: 0 with no input on the page, else one past its deepest input."""
    inputs = {r.label: [d for d in (r.record.deps if r.record else []) if d in labels and d != r.label] for r in runs}
    depths: dict[str, int] = {}

    def depth(label: str, seen: frozenset[str]) -> int:
        if label not in depths:
            parents = [p for p in inputs[label] if p not in seen]
            depths[label] = 1 + max((depth(p, seen | {label}) for p in parents), default=-1)
        return depths[label]

    for label in inputs:
        depth(label, frozenset())
    return depths


def _escape(value: object) -> str:
    return html.escape(str(value), quote=True)


def _row(name: str, value: str) -> str:
    return f"<tr><th>{_escape(name)}</th><td>{value}</td></tr>"


def _evaluation_table(evaluations: list[EvalResult]) -> str:
    if not evaluations:
        return ""
    metrics = sorted({metric for evaluation in evaluations for metric in evaluation.metrics})
    head = "".join(f"<th>{_escape(name)}</th>" for name in ["Suite", "Step", *metrics])
    rows = []
    for evaluation in sorted(evaluations, key=lambda e: (e.suite, e.step)):
        cells = [_escape(evaluation.suite), _escape(evaluation.step)]
        cells += [_escape(f"{evaluation.metrics[m]:.4g}") if m in evaluation.metrics else "" for m in metrics]
        rows.append("<tr>" + "".join(f"<td>{cell}</td>" for cell in cells) + "</tr>")
    return f'<h3>Evaluations</h3><table class="scores"><tr>{head}</tr>{"".join(rows)}</table>'


def _panel(run: Run, kind: NodeKind, evaluations: list[EvalResult]) -> str:
    record, provenance = run.record, _provenance(run)
    rows = [_row("State", _escape(run.state))]
    if provenance is not None:
        built = f"{run.when:%b} {run.when.day}, {run.when:%Y %H:%M}" + (
            f" by {provenance.built_by}" if provenance.built_by else ""
        )
        rows.append(_row("Built", _escape(built)))
        rows.append(_row("Code", _escape(provenance.label)))
        if provenance.worktree:
            rows.append(_row("Worktree", _escape(provenance.worktree)))
        if provenance.snapshot_commit:
            rows.append(_row("Snapshot", _escape(provenance.snapshot_commit[:12])))
        if provenance.note:
            rows.append(_row("Note", _escape(provenance.note)))
        if provenance.experiment:
            rows.append(_row("Experiment", _escape(provenance.experiment)))
    else:
        rows.append(_row("Code", "not recorded"))
    if record is not None and record.deps:
        rows.append(_row("Inputs", "<br>".join(f"<code>{_escape(dep)}</code>" for dep in record.deps)))
    rows.append(_row("Path", f"<code>{_escape(run.path)}</code>"))
    parts = [f"<h2><code>{_escape(run.label)}</code></h2>", f'<table class="facts">{"".join(rows)}</table>']
    if kind is NodeKind.RUN:
        parts.append(_evaluation_table(evaluations))
    if record is not None and record.result and kind is NodeKind.EVALUATION:
        parts.append(f"<h3>Result</h3><pre>{_escape(yaml.safe_dump(record.result, sort_keys=True))}</pre>")
    if record is not None and record.config:
        config = yaml.safe_dump(record.config, sort_keys=True)
        parts.append(f"<details><summary>Config</summary><pre>{_escape(config)}</pre></details>")
    return "".join(parts)


def dashboard_data(runs: Sequence[Run], experiments: Sequence[ExperimentInfo]) -> DashboardData:
    """The graph of ``runs``: nodes with their ordered positions, edges, bands, and columns.

    ``experiments`` gives each documented experiment's summary and status; an experiment a run
    records without a doc is listed with neither.
    """
    labels = {run.label for run in runs}
    by_label = {run.label: run for run in runs}
    depths = _depths(runs, labels)
    kinds = {run.label: _kind(run.record) for run in runs}
    places = {run.label: _place(_provenance(run)) for run in runs}
    scores = {run.label: _eval_result(run) for run in runs}
    evaluations: dict[str, list[EvalResult]] = {}
    for score in scores.values():
        if score is not None:
            evaluations.setdefault(score.run, []).append(score)

    positions: dict[str, tuple[float, float]] = {}
    groups: list[Group] = []
    top = TOP
    columns = sorted(set(depths.values()))
    for group in sorted(set(places.values()), key=_group_order):
        members = [label for label in labels if places[label] == group]
        rows = 0
        for depth in columns:
            column = [label for label in members if depths[label] == depth]

            def inputs_y(label: str) -> float:
                record = by_label[label].record
                ys = [positions[d][1] for d in (record.deps if record else []) if d in positions]
                return sum(ys) / len(ys) if ys else 0.0

            column.sort(key=lambda label: (inputs_y(label), label))
            for row, label in enumerate(column):
                positions[label] = (LEFT + depth * COLUMN, top + row * ROW)
            rows = max(rows, len(column))
        branch, place = group
        height = max(rows, 1) * ROW
        groups.append(Group(f"{branch}|{place}", branch, place, top, height))
        top += height + BAND_GAP

    nodes = tuple(
        Node(
            id=run.label,
            short=_short(run, scores[run.label]),
            kind=kinds[run.label],
            state=str(run.state),
            group="|".join(places[run.label]),
            source=_source(_provenance(run)),
            experiment=provenance.experiment if (provenance := _provenance(run)) is not None else None,
            when=run.when.isoformat(),
            x=positions[run.label][0],
            y=positions[run.label][1],
            panel_html=_panel(run, kinds[run.label], evaluations.get(run.label, [])),
        )
        for run in runs
    )
    edges = tuple(
        Edge(dep, run.label)
        for run in runs
        for dep in (run.record.deps if run.record else [])
        if dep in labels and dep != run.label
    )
    titles = tuple(
        Column(
            LEFT + depth * COLUMN,
            COLUMN_TITLES[
                Counter(kinds[label].value for label in labels if depths[label] == depth).most_common(1)[0][0]
            ],
        )
        for depth in columns
    )
    documented = {info.slug: info for info in experiments}
    recorded = sorted({node.experiment for node in nodes if node.experiment})
    listed = tuple(documented.get(slug, ExperimentInfo(slug, "", None)) for slug in recorded)
    width = LEFT + max(len(columns), 1) * COLUMN
    return DashboardData(nodes, edges, tuple(groups), titles, listed, width, top - BAND_GAP + BOTTOM)


def _json_for_script(value: object) -> str:
    """``value`` as JSON that cannot end the ``<script>`` element holding it."""
    return json.dumps(value).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def render_dashboard(data: DashboardData, generated_at: datetime) -> str:
    """The dashboard page for ``data``: one HTML document with its styles, data, and script inline."""
    stamp = f"Updated {generated_at:%b} {generated_at.day}, {generated_at:%Y %H:%M}"
    if not data.nodes:
        body = '<p class="empty">No runs yet. Launch an experiment with <code>--run</code> and this page fills in.</p>'
        return PAGE.replace("{{STAMP}}", _escape(stamp)).replace("{{BODY}}", body).replace("{{DATA}}", "null")
    return (
        PAGE.replace("{{STAMP}}", _escape(stamp))
        .replace("{{BODY}}", GRAPH_BODY)
        .replace("{{DATA}}", _json_for_script(asdict(data)))
    )


def checkout_docs_dir() -> Path | None:
    """The ``docs/`` of the checkout the process runs in, when there is one."""
    top_level = read_git(["rev-parse", "--show-toplevel"]).strip()
    docs = Path(top_level) / DOCS_DIR if top_level else None
    return docs if docs is not None and docs.is_dir() else None


def _experiments(docs_dir: Path | None) -> list[ExperimentInfo]:
    if docs_dir is None:
        return []
    return [
        ExperimentInfo(doc.name, doc.summary, doc.status) for doc in read_docs(docs_dir) if doc.kind is Kind.EXPERIMENT
    ]


def write_dashboard(prefix: str, docs_dir: Path | None) -> Path:
    """Write the dashboard of every output under ``prefix`` to ``{prefix}/dashboard.html``.

    ``docs_dir`` supplies experiment summaries; the file is replaced atomically, so a page opened
    while a run writes is never half written.
    """
    page = render_dashboard(dashboard_data(collect_runs(prefix), _experiments(docs_dir)), datetime.now())
    directory = Path(prefix)
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=directory, prefix=".dashboard-", suffix=".html", delete=False) as tmp:
        tmp.write(page)
    os.replace(tmp.name, directory / DASHBOARD_FILENAME)
    return directory / DASHBOARD_FILENAME


@click.command()
@click.option("--prefix", default=None, help="Read this prefix instead of REPRO_PREFIX.")
def main(prefix: str | None) -> None:
    """Write the dashboard of every output under the prefix, and print its path."""
    click.echo(write_dashboard(prefix or settings.prefix(), checkout_docs_dir()))


GRAPH_BODY = """
<div class="controls">
  <input id="filter" type="search" placeholder="Filter by name" aria-label="Filter by name">
  <select id="experiment" aria-label="Experiment"><option value="">All experiments</option></select>
  <label class="toggle"><input id="float" type="checkbox"> Float</label>
</div>
<p id="experiment-info" class="muted"></p>
<div class="graph"><svg id="graph" role="img" aria-label="Every output and the inputs it used"></svg></div>
<p class="legend muted">Filled dot: main checkout · Ring: worktree · Dashed ring: uncommitted code ·
Drag the background to pan, scroll to zoom</p>
<section id="panel" class="panel" aria-live="polite"></section>
"""

PAGE = """<!doctype html>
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
  --primary-tint: light-dark(#e2e8f0, #2c3747);
  --radius-md: 14px;
  --font-title: "Instrument Sans", "Inter", system-ui, sans-serif;
  --font-text: "Inter", system-ui, sans-serif;
  --font-code: ui-monospace, "SF Mono", Menlo, monospace;
}
[data-theme=light] { color-scheme: light; }
[data-theme=dark] { color-scheme: dark; }
* { box-sizing: border-box; }
body { margin: 0 auto; max-width: 1240px; padding: 24px; background: var(--surface); color: var(--ink);
  font: 16px/1.5 var(--font-text); }
header { display: flex; justify-content: space-between; align-items: baseline; gap: 16px; }
h1 { font: 700 34px/1.2 var(--font-title); margin: 0 0 16px; }
h2 { font: 600 20px/1.3 var(--font-title); margin: 0 0 12px; overflow-wrap: anywhere; }
h3 { font: 600 16px/1.3 var(--font-title); margin: 16px 0 8px; }
code, pre { font-family: var(--font-code); font-size: 13px; }
.muted { color: var(--ink-muted); font-size: 14px; }
.controls { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; margin-bottom: 8px; }
input[type=search], select { min-height: 44px; padding: 0 12px; border: 1px solid var(--line-strong);
  border-radius: 10px; background: var(--surface-card); color: var(--ink); font: 15px var(--font-text); }
input[type=search] { flex: 1; min-width: 220px; }
.toggle { display: flex; gap: 8px; align-items: center; min-height: 44px; font: 600 15px var(--font-title); }
.graph { border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--surface-card);
  overflow: hidden; }
#graph { display: block; width: 100%; height: 70vh; min-height: 360px; cursor: grab; touch-action: none; }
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
.node.selected circle { stroke: var(--primary); stroke-width: 3; }
.node.main-checkout.selected circle { fill: var(--primary); }
.node text { font-size: 12px; pointer-events: none; }
.faded { opacity: 0.18; }
.panel { margin-top: 16px; padding: 16px 24px; border: 1px solid var(--line); border-radius: var(--radius-md);
  background: var(--surface-card); }
.panel table { border-collapse: collapse; }
.panel th, .panel td { text-align: left; vertical-align: top; padding: 4px 16px 4px 0; font-size: 14px; }
.facts th { color: var(--ink-muted); font-weight: 500; white-space: nowrap; }
.scores th { border-bottom: 1px solid var(--line); }
pre { background: var(--surface-raised); padding: 12px; border-radius: 10px; overflow: auto; }
summary { cursor: pointer; font: 600 15px var(--font-title); margin-top: 16px; }
.empty { padding: 32px; border: 1px solid var(--line); border-radius: var(--radius-md);
  background: var(--surface-card); }
@media (prefers-reduced-motion: reduce) { * { transition: none !important; } }
</style>
</head>
<body>
<header><h1>Runs</h1><span class="muted">{{STAMP}}</span></header>
{{BODY}}
<script type="application/json" id="data">{{DATA}}</script>
<script>
"use strict";
const DATA = JSON.parse(document.getElementById("data").textContent);
if (DATA) draw(DATA);

function draw(data) {
  const NS = "http://www.w3.org/2000/svg";
  const RADIUS = {data: 9, run: 7, evaluation: 5};
  const FLOAT_KEY = "repro-dashboard-float";
  const svg = document.getElementById("graph");
  const panel = document.getElementById("panel");
  const make = (tag, attrs, parent) => {
    const el = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
    parent.appendChild(el);
    return el;
  };
  let view = {x: 0, y: 0, w: data.width, h: data.height};
  const setView = () => svg.setAttribute("viewBox", `${view.x} ${view.y} ${view.w} ${view.h}`);
  setView();

  const defs = make("defs", {}, svg);
  const marker = make("marker", {id: "arrow", viewBox: "0 0 10 10", refX: 10, refY: 5, markerWidth: 7,
    markerHeight: 7, orient: "auto-start-reverse"}, defs);
  make("path", {d: "M0 0L10 5L0 10z", fill: "context-stroke"}, marker);

  const bands = make("g", {}, svg);
  for (const group of data.groups) {
    const worktree = group.place.startsWith("worktree");
    make("rect", {class: "band" + (worktree ? " worktree" : ""), x: 8, y: group.top - 20, rx: 14,
      width: data.width - 16, height: group.height + 8}, bands);
    const title = make("text", {class: "band-title", x: 24, y: group.top + 4}, bands);
    title.textContent = group.branch || "unknown branch";
    const place = make("text", {class: "band-place", x: 24, y: group.top + 20}, bands);
    place.textContent = group.place;
  }
  for (const column of data.columns) {
    const t = make("text", {class: "column-title", x: column.x, y: data.height - 12, "text-anchor": "middle"}, bands);
    t.textContent = column.title;
  }

  const nodes = data.nodes.map(n => ({...n, hx: n.x, hy: n.y, vx: 0, vy: 0}));
  const byId = Object.fromEntries(nodes.map(n => [n.id, n]));
  const edges = data.edges.map(e => ({source: byId[e.source], target: byId[e.target]}));
  const edgeLayer = make("g", {}, svg);
  for (const edge of edges) edge.el = make("line", {class: "edge", "marker-end": "url(#arrow)"}, edgeLayer);
  const nodeLayer = make("g", {}, svg);
  for (const node of nodes) {
    node.r = RADIUS[node.kind];
    node.el = make("g", {class: `node ${node.source.replace(/ /g, "-")}`, tabindex: 0}, nodeLayer);
    make("circle", {r: node.r}, node.el);
    const label = make("text", {x: node.r + 6, y: 4}, node.el);
    label.textContent = node.short.length > 40 ? node.short.slice(0, 39) + "…" : node.short;
    make("title", {}, node.el).textContent = node.id;
    node.el.addEventListener("click", () => select(node));
    node.el.addEventListener("keydown", ev => { if (ev.key === "Enter") select(node); });
    node.el.addEventListener("mouseenter", () => highlight(node));
    node.el.addEventListener("mouseleave", () => highlight(null));
    node.el.addEventListener("pointerdown", ev => { if (floating) { dragged = node; ev.stopPropagation(); } });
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

  let selected = null;
  function select(node) {
    selected = node;
    for (const n of nodes) n.el.classList.toggle("selected", n === node);
    for (const e of edges) e.el.classList.toggle("selected", e.source === node || e.target === node);
    panel.innerHTML = node.panel_html;
  }

  const filter = document.getElementById("filter");
  const picker = document.getElementById("experiment");
  const info = document.getElementById("experiment-info");
  for (const exp of data.experiments) {
    const option = document.createElement("option");
    option.value = exp.slug;
    option.textContent = exp.slug;
    picker.appendChild(option);
  }
  function matches(node) {
    const query = filter.value.trim().toLowerCase();
    return (!query || node.id.toLowerCase().includes(query) || node.short.toLowerCase().includes(query))
      && (!picker.value || node.experiment === picker.value);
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
  filter.addEventListener("input", () => highlight(null));
  picker.addEventListener("change", () => {
    const exp = data.experiments.find(x => x.slug === picker.value);
    info.textContent = exp ? [exp.status, exp.summary].filter(Boolean).join(" · ") : "";
    highlight(null);
  });

  const point = ev => {
    const p = svg.createSVGPoint();
    p.x = ev.clientX; p.y = ev.clientY;
    return p.matrixTransform(svg.getScreenCTM().inverse());
  };
  svg.addEventListener("wheel", ev => {
    ev.preventDefault();
    const p = point(ev), scale = ev.deltaY > 0 ? 1.1 : 1 / 1.1;
    view = {x: p.x - (p.x - view.x) * scale, y: p.y - (p.y - view.y) * scale, w: view.w * scale, h: view.h * scale};
    setView();
  }, {passive: false});
  let dragged = null, panFrom = null;
  svg.addEventListener("pointerdown", ev => { panFrom = point(ev); });
  svg.addEventListener("pointermove", ev => {
    if (dragged) {
      const p = point(ev);
      dragged.x = p.x; dragged.y = p.y; dragged.vx = dragged.vy = 0;
      place();
    } else if (panFrom) {
      const p = point(ev);
      view.x -= p.x - panFrom.x; view.y -= p.y - panFrom.y;
      setView();
    }
  });
  window.addEventListener("pointerup", () => { dragged = null; panFrom = null; });

  const floatBox = document.getElementById("float");
  let floating = false;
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
    localStorage.setItem(FLOAT_KEY, on ? "1" : "0");
    if (on) { requestAnimationFrame(step); return; }
    for (const n of nodes) { n.x = n.hx; n.y = n.hy; n.vx = n.vy = 0; }
    place();
  }
  floatBox.addEventListener("change", () => setFloating(floatBox.checked));

  place();
  const runs = nodes.filter(n => n.kind === "run");
  const first = (runs.length ? runs : nodes).reduce((a, b) => (b.when > a.when ? b : a));
  select(first);
  setFloating(localStorage.getItem(FLOAT_KEY) === "1");
}
</script>
</body>
</html>
"""


if __name__ == "__main__":
    main()
