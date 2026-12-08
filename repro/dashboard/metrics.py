"""The metrics a run tracked, read back from its ``metrics.jsonl`` (written by :mod:`repro.tracking`)."""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from repro.recorded_time import file_time, recorded_time
from repro.tracking import METRICS_FILENAME, metric_lines


@dataclass(frozen=True)
class MetricPoint:
    step: int
    time: datetime
    metrics: dict[str, float]


def read_metrics(output_path: str) -> list[MetricPoint]:
    """The run's tracked points in step order (see :func:`repro.tracking.metric_lines`)."""
    lines = metric_lines(Path(output_path) / METRICS_FILENAME)
    points = [MetricPoint(line["step"], recorded_time(line["time"]), line["metrics"]) for line in lines]
    return sorted(points, key=lambda point: point.step)


def last_metric_time(output_path: str) -> datetime | None:
    """When the run last tracked a point (its metrics file's modification time), or ``None``."""
    path = Path(output_path) / METRICS_FILENAME
    return file_time(path.stat().st_mtime) if path.exists() else None
