"""Metrics a step logs with track() (repro.tracking)."""

import contextvars
import json
import multiprocessing
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import pytest

from repro.execution.artifact import Artifact
from repro.execution.lazy import ArtifactStep, run
from repro.tracking import (
    METRICS_FILENAME,
    Tracker,
    TrackingLaunch,
    current_tracker,
    running_step,
    start_metrics,
    track,
)

FRESH = TrackingLaunch(wandb_project=None, resumed=False)
RESUMED = TrackingLaunch(wandb_project=None, resumed=True)


def _tracker(path: Path, launch: TrackingLaunch = FRESH) -> Tracker:
    path.mkdir(parents=True, exist_ok=True)
    return Tracker(
        output_path=str(path),
        label=f"train@{path.name}",
        job_type="Artifact",
        config={"lr": 0.1},
        provenance={"branch": "main"},
        launch=launch,
    )


def _lines(path: Path) -> list[dict]:
    return [json.loads(line) for line in (path / METRICS_FILENAME).read_text().splitlines()]


def _steps(path: Path) -> list[int]:
    return [line["step"] for line in _lines(path)]


def test_track_appends_one_line_per_call(tmp_path):
    with running_step(_tracker(tmp_path)):
        track(1, {"train/mse": 0.5})
        track(2, {"train/mse": 0.25})
    lines = _lines(tmp_path)
    assert [(line["step"], line["metrics"]) for line in lines] == [(1, {"train/mse": 0.5}), (2, {"train/mse": 0.25})]
    assert all(line["time"] for line in lines)


def test_track_outside_a_step_raises():
    with pytest.raises(RuntimeError, match="outside a repro step"):
        track(1, {"loss": 1.0})


def _track_in(tracker: Tracker) -> None:
    with running_step(tracker):
        for step in range(20):
            current_tracker().track(step, {"x": float(step)})


def test_concurrent_steps_write_their_own_files(tmp_path):
    first, second = _tracker(tmp_path / "a"), _tracker(tmp_path / "b")
    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(contextvars.copy_context().run, _track_in, t) for t in (first, second)]
        for future in futures:
            future.result()
    assert _steps(tmp_path / "a") == list(range(20))
    assert _steps(tmp_path / "b") == list(range(20))


def _track_from_child(tracker: Tracker) -> None:
    tracker.track(3, {"loss": 0.1})


def test_a_tracker_pickles_and_tracks_from_a_child_process(tmp_path):
    tracker = _tracker(tmp_path)
    child = multiprocessing.get_context("spawn").Process(target=_track_from_child, args=(tracker,))
    child.start()
    child.join()
    assert child.exitcode == 0
    assert _lines(tmp_path)[0]["metrics"] == {"loss": 0.1}


def test_a_fresh_launch_starts_a_fresh_file(tmp_path):
    (tmp_path / METRICS_FILENAME).write_text('{"step": 1, "time": "t", "metrics": {}}\n')
    start_metrics(_tracker(tmp_path))
    assert not (tmp_path / METRICS_FILENAME).exists()


def test_a_resume_replaces_points_from_the_first_tracked_step_on(tmp_path):
    first = _tracker(tmp_path)
    for step in (50, 100, 150):
        first.track(step, {"loss": 1.0})
    resumed = _tracker(tmp_path, RESUMED)
    start_metrics(resumed)
    resumed.track(100, {"loss": 0.5})
    assert [(line["step"], line["metrics"]["loss"]) for line in _lines(tmp_path)] == [(50, 1.0), (100, 0.5)]


def _tracking_step(config: dict) -> None:
    track(1, {"loss": 2.0})


def test_a_built_step_can_track(tmp_path):
    handle = ArtifactStep(
        name="tracked",
        version="2026.12.08",
        artifact_type=Artifact,
        run=_tracking_step,
        build_config=lambda ctx: {"out": ctx.output_path},
    )
    run(handle)
    assert _steps(Path(handle.path())) == [1]


def test_a_resume_after_a_kill_mid_write_drops_the_partial_line(tmp_path):
    (tmp_path / METRICS_FILENAME).write_text(
        '{"step": 10, "time": "2026-12-08T06:00:00", "metrics": {"loss": 1.0}}\n{"step": 20, "ti'
    )
    resumed = _tracker(tmp_path, RESUMED)
    start_metrics(resumed)
    resumed.track(20, {"loss": 0.5})
    assert _steps(tmp_path) == [10, 20]


def test_a_second_resume_in_one_process_replaces_points_again(tmp_path):
    first = _tracker(tmp_path)
    for step in (50, 100, 150):
        first.track(step, {"loss": 1.0})
    for resumed_at, loss in ((100, 0.5), (50, 0.25)):
        resumed = _tracker(tmp_path, RESUMED)
        start_metrics(resumed)
        resumed.track(resumed_at, {"loss": loss})
    assert [(line["step"], line["metrics"]["loss"]) for line in _lines(tmp_path)] == [(50, 0.25)]


def test_a_point_records_its_time_with_its_utc_offset(tmp_path):
    _tracker(tmp_path).track(1, {"loss": 1.0})
    assert datetime.fromisoformat(_lines(tmp_path)[0]["time"]).utcoffset() is not None
