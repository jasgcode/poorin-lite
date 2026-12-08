"""The catch-up view: what changed since the owner last looked, what worked, and what to look at next.

Everything is computed from what the runner recorded and the experiment docs say, passed in, so the
view is a pure function of its inputs (plus each run's metrics file time, for a stalled run).

- **What changed:** data and training runs started since the last look, each with the config values
  that differ from its experiment's baseline (identity values only, from the recorded recipe) and
  whether its code differs.
- **What worked:** for each changed training run in an experiment with a baseline and a goal, its
  score on the goal next to the baseline's, at the highest step both were evaluated at, so training
  longer never wins by itself. A score within ``SAME_TOLERANCE`` of the baseline's is the same.
- **Look at next:** facts with a run (or an experiment) to open: a failed run, a run whose metrics
  stopped for ``STALL_AFTER``, a finished training run nobody evaluated, a result that contradicts
  its ``Expected:`` word, an experiment whose newest run is newer than its newest Log entry.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from repro.dashboard.graph import USER_NAMESPACE, NodeKind, node_kind
from repro.dashboard.metrics import last_metric_time
from repro.docs import Direction, Experiment, Goal, LogEntry, Prediction
from repro.evaluation.contract import EvalResult
from repro.execution.artifact import JSONValue, recorded_recipe
from repro.experiment.run_refs import Run, RunState

SAME_TOLERANCE = 0.01
STALL_AFTER = timedelta(minutes=30)


class Verdict(StrEnum):
    BETTER = "better"
    WORSE = "worse"
    SAME = "same"
    NOT_EVALUATED = "not evaluated yet"
    NO_BASELINE = "no baseline"


@dataclass(frozen=True)
class Score:
    step: int
    value: float


@dataclass(frozen=True)
class RunChange:
    label: str
    experiment: str | None
    state: RunState
    changed_config: tuple[str, ...] | None
    """Dotted config paths whose values differ from the baseline's; ``None`` when either recipe is unknown."""
    code_changed: bool | None
    """Whether the code differs from the baseline's; ``None`` without a baseline to compare."""


@dataclass(frozen=True)
class Outcome:
    label: str
    experiment: str
    run_score: Score | None
    baseline_score: Score | None
    verdict: Verdict
    expected: Prediction | None
    surprised: bool


class LookReason(StrEnum):
    FAILED = "failed"
    STALLED = "stalled"
    NOT_EVALUATED = "not evaluated"
    SURPRISED = "surprised"
    LOG_BEHIND = "log behind"
    ABANDONED = "abandoned"


@dataclass(frozen=True)
class LookAt:
    label: str
    """The run to open, or for ``LOG_BEHIND`` the experiment's slug."""
    reason: LookReason
    text: str


@dataclass(frozen=True)
class CatchUp:
    since: datetime
    changed: tuple[RunChange, ...]
    outcomes: tuple[Outcome, ...]
    look_at: tuple[LookAt, ...]


def verdict(run: Score | None, baseline: Score | None, goal: Goal) -> Verdict:
    """How ``run`` compares with ``baseline`` on ``goal``; scores at different steps don't compare."""
    if run is None or baseline is None or run.step != baseline.step:
        return Verdict.NOT_EVALUATED
    scale = abs(baseline.value) or 1.0
    if abs(run.value - baseline.value) / scale <= SAME_TOLERANCE:
        return Verdict.SAME
    lower_won = run.value < baseline.value
    return Verdict.BETTER if lower_won == (goal.direction is Direction.LOWER) else Verdict.WORSE


def config_changes(run_config: JSONValue, baseline_config: JSONValue, path: str = "") -> tuple[str, ...]:
    """The dotted paths whose values differ between two configs."""
    if isinstance(run_config, dict) and isinstance(baseline_config, dict):
        keys = sorted(set(run_config) | set(baseline_config))
        return tuple(
            changed
            for key in keys
            for changed in config_changes(
                run_config.get(key), baseline_config.get(key), f"{path}.{key}" if path else key
            )
        )
    return () if run_config == baseline_config else (path,)


def _bare(label: str) -> str:
    return USER_NAMESPACE.sub("", label)


def _experiment_of(run: Run) -> str | None:
    return run.provenance.experiment if run.provenance is not None else None


def _recipe(run: Run) -> JSONValue:
    """The identity config the run was built (or started) from, as the drift check records it."""
    recipe = recorded_recipe(run.path)
    return json.loads(recipe.payload) if recipe is not None and recipe.payload else None


def _changes(run: Run, baseline: Run | None) -> tuple[str, ...] | None:
    ours, theirs = _recipe(run), (_recipe(baseline) if baseline is not None else None)
    return config_changes(ours, theirs) if ours is not None and theirs is not None else None


def _code(run: Run) -> str | None:
    provenance = run.provenance
    return (provenance.snapshot_commit or provenance.base_commit) if provenance is not None else None


def _goal_scores(label: str, goal: Goal, evaluations: Sequence[EvalResult]) -> dict[int, float]:
    return {
        result.step: result.metrics[goal.metric]
        for result in evaluations
        if result.run == label and result.suite == goal.suite and goal.metric in result.metrics
    }


def _scores(run: str, baseline: str, goal: Goal, evaluations: Sequence[EvalResult]) -> tuple[Score | None, Score | None]:
    """The run's and the baseline's goal scores at the highest step both were evaluated at."""
    ours, theirs = _goal_scores(run, goal, evaluations), _goal_scores(baseline, goal, evaluations)
    common = set(ours) & set(theirs)
    if common:
        step = max(common)
        return Score(step, ours[step]), Score(step, theirs[step])
    return _latest(ours), _latest(theirs)


def _latest(scores: Mapping[int, float]) -> Score | None:
    return Score(max(scores), scores[max(scores)]) if scores else None


def _entry_for(run: Run, experiment: Experiment) -> LogEntry | None:
    entries = [entry for entry in experiment.log if entry.date <= run.when.date()]
    return max(entries, key=lambda entry: entry.date) if entries else None


def _outcome(
    run: Run, experiment: Experiment, goal: Goal, baseline: Run | None, evaluations: Sequence[EvalResult]
) -> Outcome:
    entry = _entry_for(run, experiment)
    expected = entry.expected if entry is not None else None
    if baseline is None:
        return Outcome(run.label, experiment.slug, None, None, Verdict.NO_BASELINE, expected, False)
    run_score, baseline_score = _scores(run.label, baseline.label, goal, evaluations)
    found = verdict(run_score, baseline_score, goal)
    surprised = expected is not None and found in (Verdict.BETTER, Verdict.WORSE, Verdict.SAME) and found != expected
    return Outcome(run.label, experiment.slug, run_score, baseline_score, found, expected, surprised)


def _look_at(
    changed: Sequence[Run],
    runs: Sequence[Run],
    outcomes: Sequence[Outcome],
    evaluated: set[str],
    experiments: Mapping[str, Experiment],
    now: datetime,
) -> list[LookAt]:
    items: list[LookAt] = []
    for run in changed:
        if run.state is RunState.FAILED:
            items.append(LookAt(run.label, LookReason.FAILED, "failed"))
        elif run.state is RunState.ABANDONED:
            items.append(LookAt(run.label, LookReason.ABANDONED, "stopped without finishing"))
        elif run.state is RunState.STARTED:
            last = last_metric_time(run.path)
            if last is not None and now - last > STALL_AFTER:
                items.append(LookAt(run.label, LookReason.STALLED, f"no new metrics since {last:%H:%M}"))
        elif node_kind(run) is NodeKind.RUN and run.label not in evaluated:
            items.append(LookAt(run.label, LookReason.NOT_EVALUATED, "finished but not evaluated"))
    for outcome in outcomes:
        if outcome.surprised:
            assert outcome.expected is not None
            items.append(
                LookAt(outcome.label, LookReason.SURPRISED, f"{outcome.verdict}, but you expected {outcome.expected}")
            )
    for slug, experiment in experiments.items():
        newest = max((run.when for run in runs if _experiment_of(run) == slug), default=None)
        logged = max((entry.date for entry in experiment.log), default=None)
        if newest is not None and (logged is None or newest.date() > logged):
            items.append(LookAt(slug, LookReason.LOG_BEHIND, "has runs its Log doesn't mention yet"))
    return items


def catch_up(
    runs: Sequence[Run],
    evaluations: Sequence[EvalResult],
    experiments: Sequence[Experiment],
    *,
    since: datetime,
    now: datetime,
) -> CatchUp:
    """The catch-up view of ``runs`` since ``since``, judged against ``experiments``."""
    by_slug = {experiment.slug: experiment for experiment in experiments}
    by_bare = {_bare(run.label): run for run in runs}

    def baseline_of(run: Run) -> Run | None:
        experiment = by_slug.get(_experiment_of(run) or "")
        return by_bare.get(_bare(experiment.baseline)) if experiment is not None and experiment.baseline else None

    changed_runs = [run for run in runs if run.when >= since and node_kind(run) is not NodeKind.EVALUATION]
    changed = []
    for run in changed_runs:
        baseline = baseline_of(run)
        changed.append(
            RunChange(
                label=run.label,
                experiment=_experiment_of(run),
                state=run.state,
                changed_config=_changes(run, baseline),
                code_changed=_code(run) != _code(baseline) if baseline is not None else None,
            )
        )
    outcomes = []
    for run in changed_runs:
        experiment = by_slug.get(_experiment_of(run) or "")
        if experiment is None or experiment.goal is None or experiment.baseline is None:
            continue
        if node_kind(run) is not NodeKind.RUN or _bare(run.label) == _bare(experiment.baseline):
            continue
        outcomes.append(_outcome(run, experiment, experiment.goal, baseline_of(run), evaluations))
    evaluated = {result.run for result in evaluations}
    look_at = _look_at(changed_runs, runs, outcomes, evaluated, by_slug, now)
    return CatchUp(since, tuple(changed), tuple(outcomes), tuple(look_at))
