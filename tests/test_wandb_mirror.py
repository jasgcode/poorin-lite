"""Mirroring tracked metrics to W&B (repro.wandb_mirror, through repro.tracking).

A small fake ``wandb`` module stands in for the real one: it records what a run was opened with,
what it logged, its summary, and how it finished.
"""

import json
import logging
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

from repro.tracking import (
    Tracker,
    TrackingLaunch,
    mirror_evaluation,
    running_step,
    start_metrics,
    track,
    tracking_launch,
)
from repro.wandb_mirror import WANDB_FILENAME, read_link, wandb_run_id

LABEL = "users/ana/toy-regression/train/lr=0.1@2026-12-08-dev"
ENTITY = "ana-lab"
WANDB = TrackingLaunch(wandb_project="toy", resumed=False)
NO_WANDB = TrackingLaunch(wandb_project=None, resumed=False)
# A stand-in for the wandb package in a child process: init records nothing and returns a run.
FAKE_WANDB_PACKAGE = """
class _Run:
    url = "https://wandb.example/run"
    entity = "ana-lab"
    def log(self, data, step): pass
    def finish(self, exit_code=0): pass
def init(**kwargs):
    return _Run()
"""


class FakeRun:
    def __init__(self, **kwargs):
        self.init = kwargs
        self.entity = ENTITY
        self.url = f"https://wandb.example/{ENTITY}/{kwargs['project']}/{kwargs['id']}"
        self.logged: list[tuple[int, dict]] = []
        self.summary: dict = {}
        self.exit_code: int | None = None

    def log(self, data, step):
        self.logged.append((step, data))

    def finish(self, exit_code=0):
        self.exit_code = exit_code


class FakeSummary(dict):
    """The public API's summary: ``update`` writes the keys and nothing else about the run."""


@pytest.fixture
def wandb(monkeypatch) -> types.SimpleNamespace:
    runs: list[FakeRun] = []
    summaries: dict[str, FakeSummary] = {}

    def init(**kwargs):
        runs.append(FakeRun(**kwargs))
        return runs[-1]

    class Api:
        def run(self, path: str) -> types.SimpleNamespace:
            return types.SimpleNamespace(summary=summaries.setdefault(path, FakeSummary()))

    fake = types.ModuleType("wandb")
    fake.init = init  # ty: ignore[unresolved-attribute]
    fake.Api = Api  # ty: ignore[unresolved-attribute]
    monkeypatch.setitem(sys.modules, "wandb", fake)
    return types.SimpleNamespace(runs=runs, summaries=summaries)


def _tracker(path: Path, launch: TrackingLaunch = WANDB) -> Tracker:
    path.mkdir(parents=True, exist_ok=True)
    return Tracker(
        output_path=str(path),
        label=LABEL,
        job_type="project.toy.ToyCheckpoint",
        config={"lr": 0.1},
        provenance={"branch": "feature-x", "experiment": "toy-lr", "worktree": "/w/feature-x"},
        launch=launch,
    )


def test_first_track_opens_one_wandb_run_named_after_the_artifact(tmp_path, wandb):
    with running_step(_tracker(tmp_path)):
        track(50, {"train/mse": 0.2})
        track(100, {"train/mse": 0.1})
    (run,) = wandb.runs
    assert run.init["project"] == "toy"
    assert run.init["name"] == LABEL
    assert run.init["group"] == "2026-12-08-dev"
    assert run.init["job_type"] == "project.toy.ToyCheckpoint"
    assert run.init["config"]["provenance"]["branch"] == "feature-x"
    assert run.init["config"]["config"] == {"lr": 0.1}
    assert set(run.init["tags"]) == {"toy-lr", "feature-x"}
    assert (run.init["id"], run.init["resume"]) == (wandb_run_id(LABEL), "allow")
    assert run.logged == [(50, {"train/mse": 0.2}), (100, {"train/mse": 0.1})]
    assert run.exit_code == 0
    assert json.loads((tmp_path / WANDB_FILENAME).read_text())["url"] == run.url


def test_a_run_id_is_stable_and_wandb_safe():
    assert wandb_run_id(LABEL) == wandb_run_id(LABEL)
    assert wandb_run_id(LABEL) != wandb_run_id(LABEL.replace("0.1", "0.2"))
    assert wandb_run_id(LABEL).isalnum() and len(wandb_run_id(LABEL)) <= 64


def test_a_step_that_never_tracks_opens_no_wandb_run(tmp_path, wandb):
    with running_step(_tracker(tmp_path)):
        pass
    assert wandb.runs == []


def test_a_failed_step_finishes_its_wandb_run_as_failed(tmp_path, wandb):
    with pytest.raises(RuntimeError, match="boom"), running_step(_tracker(tmp_path)):
        track(1, {"loss": 1.0})
        raise RuntimeError("boom")
    assert wandb.runs[0].exit_code == 1


def test_without_wandb_the_mirror_is_never_imported(tmp_path):
    script = f"""
import sys
from pathlib import Path
from repro.tracking import Tracker, TrackingLaunch, running_step, track
path = Path({str(tmp_path)!r})
tracker = Tracker(str(path), "a@1", "Artifact", {{}}, {{}}, TrackingLaunch(None, False))
with running_step(tracker):
    track(1, {{"loss": 1.0}})
print("wandb" in sys.modules)
"""
    out = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, check=True).stdout
    assert out.split() == ["False"]


def test_an_evaluation_writes_its_scores_into_the_run_summary(tmp_path, wandb):
    with running_step(_tracker(tmp_path)):
        track(1, {"loss": 1.0})
    with tracking_launch(WANDB):
        mirror_evaluation(str(tmp_path), "heldout_mse", 200, {"eval/mse": 0.0131})
    (trained,) = wandb.runs
    assert wandb.summaries == {f"{ENTITY}/toy/{trained.init['id']}": {"heldout_mse/step-200/eval/mse": 0.0131}}


def test_an_evaluation_leaves_a_failed_run_failed(tmp_path, wandb):
    with pytest.raises(RuntimeError, match="boom"), running_step(_tracker(tmp_path)):
        track(1, {"loss": 1.0})
        raise RuntimeError("boom")
    with tracking_launch(WANDB):
        mirror_evaluation(str(tmp_path), "heldout_mse", 200, {"eval/mse": 0.0131})
    (trained,) = wandb.runs  # no run reopened, so nothing finished it as a success
    assert trained.exit_code == 1


def test_a_relaunch_without_wandb_drops_the_old_link(tmp_path, wandb):
    with running_step(_tracker(tmp_path)):
        track(1, {"loss": 1.0})
    start_metrics(_tracker(tmp_path, NO_WANDB))
    assert read_link(str(tmp_path)) is None


def test_a_second_process_tracking_the_same_run_is_refused_not_mirrored_twice(tmp_path, wandb):
    package = tmp_path / "fake" / "wandb"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(FAKE_WANDB_PACKAGE)
    output = tmp_path / "out"
    with running_step(_tracker(output)):
        track(1, {"loss": 1.0})
        script = f"""
from repro.tracking import Tracker, TrackingLaunch
Tracker({str(output)!r}, {LABEL!r}, "Artifact", {{}}, {{}}, TrackingLaunch("toy", False)).track(2, {{"loss": 0.5}})
"""
        env = {**os.environ, "PYTHONPATH": str(package.parent)}
        child = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, env=env)
    assert child.returncode != 0
    assert "already mirrored to W&B by another process" in child.stderr
    assert len(wandb.runs) == 1


def test_an_evaluation_without_wandb_launch_touches_nothing(tmp_path, wandb):
    with running_step(_tracker(tmp_path)):
        track(1, {"loss": 1.0})
    mirror_evaluation(str(tmp_path), "heldout_mse", 200, {"eval/mse": 0.0131})
    assert len(wandb.runs) == 1


def test_an_evaluated_run_without_wandb_json_logs_and_goes_on(tmp_path, wandb, caplog):
    with caplog.at_level(logging.INFO), tracking_launch(WANDB):
        mirror_evaluation(str(tmp_path), "heldout_mse", 200, {"eval/mse": 0.0131})
    assert wandb.runs == []
    assert "no W&B run" in caplog.text
