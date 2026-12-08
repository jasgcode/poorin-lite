"""Metrics a step logs while it runs: ``track(step, metrics)``.

Each call appends one line to ``{output_path}/metrics.jsonl``, flushed at once so the dashboard sees
it while the run trains: ``{"step": 50, "time": "2026-12-08T06:19:00", "metrics": {"train/mse": 0.1}}``.
The file is part of the output, so it travels with the artifact.

The step's :class:`Tracker` is found through a context variable the step function sets around the
step's ``run`` (the runner copies context variables into each step's thread). A step that starts
threads, worker processes or a multi-GPU job hands them :func:`current_tracker`'s value, which
pickles. One process logs each run: with DDP, the step tracks on rank 0 only.

A fresh launch starts a fresh file. A resumed launch keeps it, and the first point it logs replaces
the points at or past that step, so a run continued from a checkpoint shows one curve. That first
point is marked on disk when the step starts (:func:`start_metrics`), so whichever process logs it
trims once, and every launch trims again.

When the launch passed ``--wandb PROJECT``, each tracked point is also mirrored to W&B
(:mod:`repro.wandb_mirror`); the step's W&B run finishes when the step does. One process mirrors each
run: a second process that tracks the same run is refused rather than opening a second W&B run.
"""

import contextlib
import contextvars
import json
import threading
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from repro.execution.artifact import JSONValue
from repro.recorded_time import now
from repro.wandb_mirror import WANDB_FILENAME, WandbRun, open_run, write_eval_summary

METRICS_FILENAME = "metrics.jsonl"
# Beside the metrics file while a resumed launch's step has not logged its first point.
RESUME_MARKER_FILENAME = ".metrics.resume"


@dataclass(frozen=True)
class TrackingLaunch:
    """How a launch tracks: where metrics are mirrored, and whether it resumes earlier runs."""

    wandb_project: str | None
    resumed: bool


NOT_LAUNCHED = TrackingLaunch(wandb_project=None, resumed=False)

_lock = threading.Lock()
# The launch installed with tracking_launch, innermost last.
_launches: list[TrackingLaunch] = []
_wandb_lock = threading.Lock()
# The W&B run each step this process tracks has open, by output path.
_wandb_runs: dict[str, WandbRun] = {}


@contextlib.contextmanager
def tracking_launch(launch: TrackingLaunch) -> Iterator[TrackingLaunch]:
    """Make ``launch`` this process's tracking launch until the block exits (the runner's threads see it)."""
    with _lock:
        _launches.append(launch)
    try:
        yield launch
    finally:
        with _lock:
            _launches.remove(launch)


def current_tracking_launch() -> TrackingLaunch:
    with _lock:
        return _launches[-1] if _launches else NOT_LAUNCHED


@dataclass(frozen=True)
class Tracker:
    """Where one step's metrics go. Pickles, so a step can hand it to the processes it starts."""

    output_path: str
    label: str
    """``name@version``."""
    job_type: str
    config: JSONValue
    provenance: dict[str, JSONValue]
    launch: TrackingLaunch

    @property
    def metrics_path(self) -> Path:
        return Path(self.output_path) / METRICS_FILENAME

    @property
    def resume_marker(self) -> Path:
        return Path(self.output_path) / RESUME_MARKER_FILENAME

    def track(self, step: int, metrics: Mapping[str, float]) -> None:
        """Append ``metrics`` at ``step`` to the run's metrics file."""
        line = json.dumps({"step": step, "time": now().isoformat(timespec="seconds"), "metrics": dict(metrics)})
        with _lock:
            if self.launch.resumed and self._claim_resume():
                self._drop_from(step)
            with self.metrics_path.open("a") as f:
                f.write(line + "\n")
        if self.launch.wandb_project is not None:
            self._wandb_run(self.launch.wandb_project).log(step, metrics)

    def _wandb_run(self, project: str) -> WandbRun:
        with _wandb_lock:
            if self.output_path not in _wandb_runs:
                _wandb_runs[self.output_path] = open_run(
                    project, self.output_path, self.label, self.job_type, self.config, self.provenance
                )
            return _wandb_runs[self.output_path]

    def _claim_resume(self) -> bool:
        """Whether this is the resumed step's first point: removing the marker succeeds once, in one process."""
        try:
            self.resume_marker.unlink()
        except FileNotFoundError:
            return False
        return True

    def _drop_from(self, step: int) -> None:
        """Keep only the points before ``step``: a resumed run logs the rest again."""
        kept = [line for line in metric_lines(self.metrics_path) if line["step"] < step]
        self.metrics_path.write_text("".join(f"{json.dumps(line)}\n" for line in kept))


def metric_lines(path: Path) -> list[dict[str, Any]]:
    """The parsed lines of a ``metrics.jsonl``; none when it doesn't exist.

    A run may be writing its last line as this reads, or was killed mid-write, so a final line
    that does not parse is skipped.

    Raises:
        ValueError: A line before the last does not parse; the message names the file and line.
    """
    if not path.exists():
        return []
    lines = path.read_text().splitlines()
    parsed = []
    for number, line in enumerate(lines, start=1):
        try:
            parsed.append(json.loads(line))
        except json.JSONDecodeError as e:
            if number == len(lines):
                break
            raise ValueError(f"{path}: {METRICS_FILENAME} line {number} is not JSON") from e
    return parsed


_current: contextvars.ContextVar[Tracker] = contextvars.ContextVar("repro_tracker")


@contextlib.contextmanager
def running_step(tracker: Tracker) -> Iterator[Tracker]:
    """Make ``tracker`` the current step's tracker in this context until the block exits.

    On exit, the step's W&B run, if one opened, finishes: as failed when the block raised.
    """
    token = _current.set(tracker)
    try:
        yield tracker
    except BaseException:
        _finish_wandb(tracker, failed=True)
        raise
    else:
        _finish_wandb(tracker, failed=False)
    finally:
        _current.reset(token)


def _finish_wandb(tracker: Tracker, *, failed: bool) -> None:
    with _wandb_lock:
        run = _wandb_runs.pop(tracker.output_path, None)
    if run is not None:
        run.finish(failed=failed)


def current_tracker() -> Tracker:
    """The running step's tracker.

    Raises:
        RuntimeError: Called outside a repro step.
    """
    try:
        return _current.get()
    except LookupError:
        raise RuntimeError(
            "track() is called outside a repro step; pass the step's current_tracker() to the code that logs"
        ) from None


def track(step: int, metrics: Mapping[str, float]) -> None:
    """Log ``metrics`` at ``step`` for the running step."""
    current_tracker().track(step, metrics)


def start_metrics(tracker: Tracker) -> None:
    """Ready the step's output for this launch's tracking.

    A fresh launch starts a fresh metrics file; a resumed launch keeps the one it continues and marks
    it to be trimmed at the first point it logs. The previous launch's W&B link goes either way: a
    launch that mirrors writes its own.
    """
    (Path(tracker.output_path) / WANDB_FILENAME).unlink(missing_ok=True)
    if tracker.launch.resumed:
        tracker.resume_marker.touch()
    else:
        tracker.metrics_path.unlink(missing_ok=True)


def mirror_evaluation(run_path: str, suite: str, step: int, metrics: Mapping[str, float]) -> None:
    """Write an evaluation's scores into the evaluated run's W&B summary, when the launch mirrors to W&B."""
    if current_tracking_launch().wandb_project is not None:
        write_eval_summary(run_path, suite, step, metrics)
