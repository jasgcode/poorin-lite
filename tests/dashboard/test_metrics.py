"""Reading the metrics a run tracked (repro.dashboard.metrics)."""

import os
from datetime import datetime

import pytest

from repro.dashboard.metrics import last_metric_time, read_metrics
from repro.tracking import METRICS_FILENAME


def _write(tmp_path, *lines: str) -> None:
    (tmp_path / METRICS_FILENAME).write_text("".join(f"{line}\n" for line in lines))


def _line(step: int, mse: float) -> str:
    return f'{{"step": {step}, "time": "2026-12-08T06:19:00", "metrics": {{"train/mse": {mse}}}}}'


def test_metrics_are_read_in_step_order(tmp_path):
    _write(tmp_path, _line(100, 0.2), _line(50, 0.4))
    points = read_metrics(str(tmp_path))
    assert [(p.step, p.metrics) for p in points] == [(50, {"train/mse": 0.4}), (100, {"train/mse": 0.2})]


def test_a_half_written_last_line_is_skipped(tmp_path):
    (tmp_path / METRICS_FILENAME).write_text(_line(50, 0.4) + '\n{"step": 100, "ti')
    assert [p.step for p in read_metrics(str(tmp_path))] == [50]


def test_a_bad_line_in_the_middle_raises(tmp_path):
    _write(tmp_path, _line(50, 0.4), "not json", _line(100, 0.2))
    with pytest.raises(ValueError, match=f"{METRICS_FILENAME} line 2"):
        read_metrics(str(tmp_path))


def test_no_metrics_file_reads_as_no_points(tmp_path):
    assert read_metrics(str(tmp_path)) == []
    assert last_metric_time(str(tmp_path)) is None


def test_the_last_metric_time_is_when_the_file_last_grew(tmp_path):
    _write(tmp_path, _line(50, 0.4))
    grew = datetime(2026, 12, 8, 6, 30).astimezone()
    os.utime(tmp_path / METRICS_FILENAME, (grew.timestamp(), grew.timestamp()))
    assert last_metric_time(str(tmp_path)) == grew
