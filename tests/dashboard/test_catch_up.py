"""What changed, what worked, and what to look at next (repro.dashboard.catch_up)."""

import datetime as dt
import json
import os
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from repro.dashboard.catch_up import (
    CatchUp,
    LookReason,
    Score,
    Verdict,
    catch_up,
    config_changes,
    verdict,
)
from repro.docs import Direction, Experiment, Goal, LogEntry, Prediction
from repro.evaluation.evaluate import eval_results
from repro.execution.artifact import write_started_recipe
from repro.execution.step_status import STATUS_FAILED, STATUS_RUNNING, StatusFile, step_lock
from repro.experiment.run_refs import RunState, collect_runs
from repro.tracking import METRICS_FILENAME
from tests.dashboard.fixtures import make_provenance, write_evaluation, write_output

NOW = datetime(2026, 12, 8, 12, 0).astimezone()
SINCE = datetime(2026, 12, 8, 6, 0).astimezone()
GOAL = Goal("heldout_mse", "eval/mse", Direction.LOWER)
DATA = "users/ana/toy/data@2026-12-01-dev"
BASELINE = "users/ana/toy/train/lr=0.05@2026-12-01-dev"


@pytest.fixture
def prefix(tmp_path) -> Path:
    return tmp_path / "prefix"


def _experiment(*log: LogEntry, baseline: str | None = BASELINE, goal: Goal | None = GOAL) -> Experiment:
    return Experiment("toy-lr", "Does a lower lr win?", "open", baseline, goal, log, Path("toy-lr.md"))


def _entry(day: int, expected: Prediction | None) -> LogEntry:
    return LogEntry(dt.date(2026, 12, day), expected, f"{expected or 'something'}. Because.")


def _train(prefix: Path, lr: float, version: str = "2026-12-08-dev", when: str = "2026-12-08T09:00:00", **fields):
    payload = {"lr": lr, "steps": 200, "output_path": "<output_path>"}
    return write_output(
        prefix,
        f"users/ana/toy/train/lr={lr}",
        version,
        deps=(DATA,),
        provenance=make_provenance(created_at=when, experiment="toy-lr", **fields),
        config={"lr": lr},
        payload=payload,
    )


@pytest.fixture
def baseline(prefix) -> str:
    label = _train(prefix, 0.05, "2026-12-01-dev", "2026-12-01T09:00:00", snapshot_commit="aaa1111")
    for step, mse in ((100, 0.02), (200, 0.0131)):
        write_evaluation(prefix, label, step, mse, provenance=make_provenance(created_at="2026-12-01T10:00:00"))
    return label


def _catch_up(prefix: Path, *experiments: Experiment, since: datetime = SINCE, now: datetime = NOW) -> CatchUp:
    return catch_up(collect_runs(str(prefix)), eval_results(str(prefix)), experiments, since=since, now=now)


def _labels(items) -> list[str]:
    return [item.label for item in items]


def test_only_runs_since_the_last_look_are_listed_as_changed(prefix, baseline):
    new = _train(prefix, 0.1)
    changed = _catch_up(prefix, _experiment()).changed
    assert _labels(changed) == [new]


def test_a_change_names_the_config_values_that_differ_from_the_baseline(prefix, baseline):
    _train(prefix, 0.1)
    (change,) = _catch_up(prefix, _experiment()).changed
    assert change.changed_config == ("lr",)
    assert change.experiment == "toy-lr"


def test_code_changed_compares_snapshot_or_base_commits(prefix, baseline):
    same = _train(prefix, 0.1, snapshot_commit="aaa1111")
    other = _train(prefix, 0.2, snapshot_commit="bbb2222")
    changed = {change.label: change.code_changed for change in _catch_up(prefix, _experiment()).changed}
    assert changed == {same: False, other: True}


def test_config_changes_list_dotted_paths():
    assert config_changes({"model": {"width": 64}, "lr": 0.1}, {"model": {"width": 32}, "lr": 0.1}) == ("model.width",)
    assert config_changes({"a": 1, "b": 2}, {"a": 1}) == ("b",)


def test_a_lower_goal_makes_a_lower_score_better():
    assert verdict(Score(200, 0.010), Score(200, 0.013), GOAL) is Verdict.BETTER
    assert verdict(Score(200, 0.020), Score(200, 0.013), GOAL) is Verdict.WORSE
    higher = Goal("acc", "eval/acc", Direction.HIGHER)
    assert verdict(Score(200, 0.9), Score(200, 0.8), higher) is Verdict.BETTER


def test_within_one_percent_is_same():
    assert verdict(Score(200, 0.01309), Score(200, 0.0131), GOAL) is Verdict.SAME
    assert verdict(Score(200, 0.0129), Score(200, 0.0131), GOAL) is Verdict.BETTER


def test_scores_compare_at_the_highest_step_both_evaluated(prefix):
    baseline = _train(prefix, 0.05, "2026-12-01-dev", "2026-12-01T09:00:00")
    write_evaluation(prefix, baseline, 100, 0.02)
    run = _train(prefix, 0.1)
    write_evaluation(prefix, run, 100, 0.03)
    write_evaluation(prefix, run, 200, 0.001)
    (outcome,) = _catch_up(prefix, _experiment()).outcomes
    assert (outcome.run_score, outcome.baseline_score) == (Score(100, 0.03), Score(100, 0.02))
    assert outcome.verdict is Verdict.WORSE


def test_a_run_without_a_goal_suite_evaluation_is_not_evaluated_yet(prefix, baseline):
    run = _train(prefix, 0.1)
    write_evaluation(prefix, run, 200, 0.001, suite="other_suite")
    (outcome,) = _catch_up(prefix, _experiment()).outcomes
    assert outcome.verdict is Verdict.NOT_EVALUATED


def test_a_missing_baseline_reads_no_baseline_not_an_error(prefix):
    run = _train(prefix, 0.1)
    write_evaluation(prefix, run, 200, 0.001)
    (outcome,) = _catch_up(prefix, _experiment(baseline="users/ana/toy/train/gone@2026-11-01-dev")).outcomes
    assert outcome.verdict is Verdict.NO_BASELINE


def test_the_baseline_may_be_named_without_the_user_namespace(prefix, baseline):
    run = _train(prefix, 0.1)
    write_evaluation(prefix, run, 200, 0.001)
    (outcome,) = _catch_up(prefix, _experiment(baseline="toy/train/lr=0.05@2026-12-01-dev")).outcomes
    assert outcome.verdict is Verdict.BETTER


def test_a_run_belongs_to_the_latest_log_entry_on_or_before_its_day(prefix, baseline):
    run = _train(prefix, 0.1)
    write_evaluation(prefix, run, 200, 0.001)
    log = (_entry(1, Prediction.WORSE), _entry(7, Prediction.BETTER), _entry(9, Prediction.SAME))
    (outcome,) = _catch_up(prefix, _experiment(*log)).outcomes
    assert outcome.expected is Prediction.BETTER


def test_a_verdict_unlike_the_prediction_is_a_surprise_and_listed_to_look_at(prefix, baseline):
    run = _train(prefix, 0.1)
    write_evaluation(prefix, run, 200, 0.05)
    result = _catch_up(prefix, _experiment(_entry(8, Prediction.BETTER)))
    (outcome,) = result.outcomes
    assert (outcome.verdict, outcome.surprised) == (Verdict.WORSE, True)
    assert (run, LookReason.SURPRISED) in [(item.label, item.reason) for item in result.look_at]


def test_no_prediction_means_no_surprise_check(prefix, baseline):
    run = _train(prefix, 0.1)
    write_evaluation(prefix, run, 200, 0.05)
    (outcome,) = _catch_up(prefix, _experiment(_entry(8, None))).outcomes
    assert (outcome.expected, outcome.surprised) == (None, False)


def _metrics_written_ago(prefix: Path, label: str, minutes: int) -> None:
    name, _, version = label.rpartition("@")
    path = prefix / name / version / METRICS_FILENAME
    path.write_text('{"step": 1, "time": "2026-12-08T09:00:00", "metrics": {"loss": 1.0}}\n')
    written = (NOW - timedelta(minutes=minutes)).timestamp()
    os.utime(path, (written, written))


def _set_status(prefix: Path, label: str, status: str) -> None:
    name, _, version = label.rpartition("@")
    StatusFile(str(prefix / name / version)).write_status(status)


def _building(prefix: Path, label: str):
    """Hold ``label``'s lock as a live build does; the status reads ``RUNNING`` while it is held."""
    name, _, version = label.rpartition("@")
    return step_lock(str(prefix / name / version), label, force_rerun=True)


def test_look_at_lists_failed_stalled_unevaluated_and_log_behind(prefix, baseline):
    failed = _train(prefix, 0.2)
    _set_status(prefix, failed, STATUS_FAILED)
    stalled = _train(prefix, 0.3)
    _metrics_written_ago(prefix, stalled, 31)
    moving = _train(prefix, 0.4)
    _metrics_written_ago(prefix, moving, 29)
    unevaluated = _train(prefix, 0.1)
    with _building(prefix, stalled), _building(prefix, moving):
        look_at = {(item.label, item.reason) for item in _catch_up(prefix, _experiment(_entry(7, None))).look_at}
    assert look_at == {
        (failed, LookReason.FAILED),
        (stalled, LookReason.STALLED),
        (unevaluated, LookReason.NOT_EVALUATED),
        ("toy-lr", LookReason.LOG_BEHIND),
    }


def test_a_build_that_stopped_without_finishing_is_listed_to_look_at(prefix, baseline):
    abandoned = _train(prefix, 0.2)
    _set_status(prefix, abandoned, STATUS_RUNNING)  # no build holds the lock: it died mid-step
    look_at = {(item.label, item.reason) for item in _catch_up(prefix, _experiment()).look_at}
    assert (abandoned, LookReason.ABANDONED) in look_at


def test_a_run_still_building_is_listed_under_its_experiment(prefix, baseline):
    path = prefix / "users/ana/toy/train/lr=0.02/2026-12-08-dev"
    payload = json.dumps({"lr": 0.02, "steps": 200, "output_path": "<output_path>"})
    write_started_recipe(
        str(path),
        "abc",
        payload,
        make_provenance(created_at="2026-12-08T09:00:00", experiment="toy-lr"),
        [DATA],
    )
    with step_lock(str(path), "train"):
        (change,) = _catch_up(prefix, _experiment()).changed
    assert (change.label, change.experiment, change.state, change.changed_config) == (
        "users/ana/toy/train/lr=0.02@2026-12-08-dev",
        "toy-lr",
        RunState.STARTED,
        ("lr",),
    )


def test_config_changes_are_unknown_when_the_baseline_recorded_no_recipe(prefix):
    write_output(
        prefix,
        "users/ana/toy/train/lr=0.05",
        "2026-12-01-dev",
        deps=(DATA,),
        provenance=make_provenance(created_at="2026-12-01T09:00:00", experiment="toy-lr"),
    )
    _train(prefix, 0.1)
    (change,) = _catch_up(prefix, _experiment()).changed
    assert change.changed_config is None


def test_no_common_evaluated_step_means_no_verdict_yet(prefix):
    baseline = _train(prefix, 0.05, "2026-12-01-dev", "2026-12-01T09:00:00")
    write_evaluation(prefix, baseline, 100, 0.02)
    run = _train(prefix, 0.1)
    write_evaluation(prefix, run, 200, 0.001)
    (outcome,) = _catch_up(prefix, _experiment(_entry(8, Prediction.WORSE))).outcomes
    assert (outcome.verdict, outcome.surprised) == (Verdict.NOT_EVALUATED, False)


def test_the_baseline_is_not_judged_against_itself(prefix):
    baseline = _train(prefix, 0.05, "2026-12-08-dev", "2026-12-08T08:00:00")
    write_evaluation(prefix, baseline, 200, 0.0131)
    run = _train(prefix, 0.1)
    write_evaluation(prefix, run, 200, 0.001)
    experiment = _experiment(_entry(8, Prediction.BETTER), baseline="users/ana/toy/train/lr=0.05@2026-12-08-dev")
    result = _catch_up(prefix, experiment)
    assert _labels(result.outcomes) == [run]
    assert baseline not in _labels(result.look_at)
