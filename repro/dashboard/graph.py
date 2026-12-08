"""The dashboard's graph: every output as a node, with its ordered position, and its detail panel.

It reads only what the runner records beside each output (``.artifact.json`` and the status file).

An arrow runs from each recorded input to the output that used it, so the graph flows left to right:
data, training runs, evaluations. Outputs are grouped by where their code came from, a branch in the
main checkout or in a linked worktree, and each group is a band. The layout is computed here and is
still by default; the page's "Float" checkbox lets a force layout move it. Clicking a node shows what
the record says about it, including a training run's evaluation scores.
"""

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath

import yaml

from repro.evaluation.contract import EvalResult
from repro.execution.artifact import result_type_name
from repro.experiment.run_refs import Run
from repro.provenance import Provenance
from repro.wandb_mirror import read_link

USER_NAMESPACE = re.compile(r"^users/[^/]+/")
# Layout, in SVG units: the band labels' gutter, a column's width, a row's height, and the gap
# between bands.
LEFT = 190
COLUMN = 300
ROW = 58
BAND_GAP = 34
TOP = 44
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
    """What the graph prints above the node: the name without ``users/<you>/``, or an evaluation's suite and step."""
    detail: str
    """What it prints below: the version, or an evaluation's first score."""
    kind: NodeKind
    state: str
    group: str
    source: CodeSource
    experiment: str | None
    when: str
    x: float
    y: float
    panel: "Panel"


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


def node_kind(run: Run) -> NodeKind:
    """An evaluation by its result type, a run if it has inputs, else data."""
    if run.record is not None and run.record.result_type == result_type_name(EvalResult):
        return NodeKind.EVALUATION
    return NodeKind.RUN if run.deps else NodeKind.DATA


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
    main, unknown = CodeSource.MAIN_CHECKOUT.value, CodeSource.UNKNOWN.value
    rank = 0 if place.startswith(main) else 2 if place.startswith(unknown) else 1
    return rank, place, branch


def eval_result(run: Run) -> EvalResult | None:
    """The evaluation an output records, or ``None`` for any other output."""
    record = run.record
    if record is None or record.result_type != result_type_name(EvalResult) or not record.result:
        return None
    metrics = record.result.get("metrics")
    assert isinstance(metrics, dict), f"{run.label}: an evaluation record without metrics"
    # The record stores a NaN or infinite score as null; such a score has no value to show.
    finite = {name: value for name, value in metrics.items() if value is not None}
    return EvalResult.model_validate({**record.result, "metrics": finite, "path": run.path})


def _caption(run: Run, evaluation: EvalResult | None) -> tuple[str, str]:
    """The (short, detail) lines the graph prints above and below a node."""
    if evaluation is None:
        name, _, version = USER_NAMESPACE.sub("", run.label).rpartition("@")
        return name, version
    score = ""
    if evaluation.metrics:
        metric, value = min(evaluation.metrics.items())
        score = f"{metric} {value:.4g}"
    return f"{evaluation.suite} step {evaluation.step}", score


def _natural(text: str) -> list[int | str]:
    """``text`` split so its numbers sort as numbers: ``step-50`` before ``step-100``."""
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", text)]


def _depths(runs: Sequence[Run], labels: set[str]) -> dict[str, int]:
    """Each output's column: 0 with no input on the page, else one past its deepest input."""
    inputs = {r.label: [d for d in r.deps if d in labels and d != r.label] for r in runs}
    depths: dict[str, int] = {}

    def depth(label: str, seen: frozenset[str]) -> int:
        if label not in depths:
            parents = [p for p in inputs[label] if p not in seen]
            depths[label] = 1 + max((depth(p, seen | {label}) for p in parents), default=-1)
        return depths[label]

    for label in inputs:
        depth(label, frozenset())
    return depths


@dataclass(frozen=True)
class Fact:
    name: str
    value: str
    code: bool = False
    """Shown in a monospace font: a path or a ``name@version``."""


@dataclass(frozen=True)
class EvaluationRow:
    suite: str
    step: int
    values: tuple[str, ...]
    """One per metric, formatted; empty where the evaluation has no such metric."""


@dataclass(frozen=True)
class EvaluationTable:
    metrics: tuple[str, ...]
    rows: tuple[EvaluationRow, ...]


@dataclass(frozen=True)
class Panel:
    """What the page shows about one output. All plain text: the page sets it with ``textContent``."""

    title: str
    facts: tuple[Fact, ...]
    evaluations: EvaluationTable | None
    result_yaml: str | None
    config_yaml: str | None
    wandb_url: str | None


def _evaluation_table(evaluations: list[EvalResult]) -> EvaluationTable | None:
    if not evaluations:
        return None
    metrics = tuple(sorted({metric for evaluation in evaluations for metric in evaluation.metrics}))
    rows = tuple(
        EvaluationRow(
            evaluation.suite,
            evaluation.step,
            tuple(f"{evaluation.metrics[m]:.4g}" if m in evaluation.metrics else "" for m in metrics),
        )
        for evaluation in sorted(evaluations, key=lambda e: (e.suite, e.step))
    )
    return EvaluationTable(metrics, rows)


def _panel(run: Run, kind: NodeKind, evaluations: list[EvalResult]) -> Panel:
    record, provenance = run.record, run.provenance
    facts = [Fact("State", str(run.state))]
    if provenance is not None:
        built = f"{run.when:%b} {run.when.day}, {run.when:%Y %H:%M}" + (
            f" by {provenance.built_by}" if provenance.built_by else ""
        )
        facts += [Fact("Built", built), Fact("Code", provenance.label)]
        optional = (
            ("Worktree", provenance.worktree, True),
            ("Host", provenance.host, False),
            ("Snapshot", provenance.snapshot_commit[:12] if provenance.snapshot_commit else None, True),
            ("Note", provenance.note, False),
            ("Experiment", provenance.experiment, False),
        )
        facts += [Fact(name, value, code) for name, value, code in optional if value]
    else:
        facts.append(Fact("Code", "not recorded"))
    facts += [Fact("Input", dep, code=True) for dep in run.deps]
    facts.append(Fact("Path", run.path, code=True))
    link = read_link(run.path)
    return Panel(
        title=run.label,
        facts=tuple(facts),
        evaluations=_evaluation_table(evaluations) if kind is NodeKind.RUN else None,
        result_yaml=yaml.safe_dump(record.result, sort_keys=True)
        if record is not None and record.result and kind is NodeKind.EVALUATION
        else None,
        config_yaml=yaml.safe_dump(record.config, sort_keys=True) if record is not None and record.config else None,
        wandb_url=link.url if link is not None else None,
    )


def dashboard_data(runs: Sequence[Run], experiments: Sequence[ExperimentInfo]) -> DashboardData:
    """The graph of ``runs``: nodes with their ordered positions, edges, bands, and columns.

    ``experiments`` gives each documented experiment's summary and status; an experiment a run
    records without a doc is listed with neither.
    """
    labels = {run.label for run in runs}
    by_label = {run.label: run for run in runs}
    depths = _depths(runs, labels)
    kinds = {run.label: node_kind(run) for run in runs}
    places = {run.label: _place(run.provenance) for run in runs}
    hosts = {run.label: (p.host if (p := run.provenance) is not None else None) for run in runs}
    if len({host for host in hosts.values() if host}) > 1:  # name the machine only when there are several
        places = {
            label: (branch, f"{place} on {hosts[label]}" if hosts[label] else place)
            for label, (branch, place) in places.items()
        }
    scores = {run.label: eval_result(run) for run in runs}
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
                ys = [positions[d][1] for d in by_label[label].deps if d in positions]
                return sum(ys) / len(ys) if ys else 0.0

            column.sort(key=lambda label: (inputs_y(label), _natural(label)))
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
            short=_caption(run, scores[run.label])[0],
            detail=_caption(run, scores[run.label])[1],
            kind=kinds[run.label],
            state=str(run.state),
            group="|".join(places[run.label]),
            source=_source(run.provenance),
            experiment=provenance.experiment if (provenance := run.provenance) is not None else None,
            when=run.when.isoformat(),
            x=positions[run.label][0],
            y=positions[run.label][1],
            panel=_panel(run, kinds[run.label], evaluations.get(run.label, [])),
        )
        for run in runs
    )
    edges = tuple(Edge(dep, run.label) for run in runs for dep in run.deps if dep in labels and dep != run.label)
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
