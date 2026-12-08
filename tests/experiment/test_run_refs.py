# Copyright The Marin Authors
# SPDX-License-Identifier: Apache-2.0

"""Short references to runs (repro.experiment.run_refs)."""

from pathlib import Path

import pytest

from repro.execution.artifact import ArtifactRecord, write_record
from repro.execution.step_status import STATUS_RUNNING, STATUS_SUCCESS, StatusFile, step_lock
from repro.experiment.run_refs import RunRefError, RunState, resolve_run, resume_version, run_state
from repro.provenance import username_segment

ACCEPT_OLD = "accept-2026-10-11-dev"
ACCEPT_NEW = "accept-2026-10-12-2-dev"
PROBE = "probe-2026-10-12-3-dev"
OLD_TOKEN = "20261011-210614-7f16-dev"


@pytest.fixture
def prefix(tmp_path) -> Path:
    return tmp_path / "prefix"


def _run(prefix: Path, name: str, version: str, status: str = STATUS_SUCCESS) -> None:
    path = prefix / name / version
    path.mkdir(parents=True)
    write_record(ArtifactRecord(name=name, version=version, output_path=str(path)))
    StatusFile(str(path)).write_status(status)


def _dev(name: str) -> str:
    return f"users/{username_segment()}/{name}"


def _version(prefix: Path, ref: str, *, finished_only: bool = True) -> str:
    return resolve_run(str(prefix), ref, finished_only=finished_only).label.rpartition("@")[2]


def test_a_full_version_resolves_to_itself(prefix):
    _run(prefix, _dev("episode/wam"), ACCEPT_NEW)
    _run(prefix, "episode/wam", "2026.10.13")
    assert _version(prefix, f"episode/wam@{ACCEPT_NEW}") == ACCEPT_NEW
    assert _version(prefix, "episode/wam@2026.10.13") == "2026.10.13"


def test_a_short_form_resolves_to_its_dev_version(prefix):
    _run(prefix, _dev("episode/wam"), ACCEPT_OLD)
    _run(prefix, _dev("episode/wam"), ACCEPT_NEW)
    assert _version(prefix, "episode/wam@accept-2026-10-12-2") == ACCEPT_NEW


def test_latest_orders_by_date_then_count(prefix):
    _run(prefix, _dev("episode/wam"), "2026-10-12-10-dev")
    _run(prefix, _dev("episode/wam"), "2026-10-12-9-dev")
    _run(prefix, _dev("episode/wam"), "2026-10-11-30-dev")
    assert _version(prefix, "episode/wam@latest") == "2026-10-12-10-dev"


def test_an_old_token_version_resolves_only_by_its_full_version(prefix):
    _run(prefix, _dev("episode/wam"), OLD_TOKEN)
    assert _version(prefix, f"episode/wam@{OLD_TOKEN}") == OLD_TOKEN
    with pytest.raises(RunRefError):
        resolve_run(str(prefix), "episode/wam@latest", finished_only=True)


def test_a_label_resolves_to_its_latest_run_by_version_time(prefix):
    # Written newest first, so file times disagree with the versions' dates.
    _run(prefix, _dev("episode/wam"), ACCEPT_NEW)
    _run(prefix, _dev("episode/wam"), ACCEPT_OLD)
    _run(prefix, _dev("episode/wam"), PROBE)
    assert _version(prefix, "episode/wam@accept") == ACCEPT_NEW


def test_latest_resolves_to_the_latest_dev_run(prefix):
    _run(prefix, _dev("episode/wam"), ACCEPT_OLD)
    _run(prefix, _dev("episode/wam"), PROBE)
    _run(prefix, "episode/wam", "2026.10.13")
    assert _version(prefix, "episode/wam@latest") == PROBE


def test_an_unfinished_run_is_skipped_only_when_finished_runs_are_asked_for(prefix):
    _run(prefix, _dev("episode/wam"), ACCEPT_OLD)
    _run(prefix, _dev("episode/wam"), ACCEPT_NEW, status=STATUS_RUNNING)
    assert _version(prefix, "episode/wam@accept") == ACCEPT_OLD
    assert _version(prefix, "episode/wam@accept", finished_only=False) == ACCEPT_NEW


def test_an_unknown_reference_lists_the_versions_there_are(prefix):
    _run(prefix, _dev("episode/wam"), ACCEPT_NEW)
    with pytest.raises(RunRefError, match=ACCEPT_NEW):
        resolve_run(str(prefix), "episode/wam@ffff", finished_only=True)


def test_resume_takes_a_full_version_a_short_form_latest_or_a_label(prefix):
    _run(prefix, _dev("episode/wam"), ACCEPT_NEW, status=STATUS_RUNNING)
    _run(prefix, _dev("episode/vla"), ACCEPT_NEW, status=STATUS_RUNNING)  # one sweep, one version
    _run(prefix, _dev("episode/wam"), ACCEPT_OLD)
    assert resume_version(str(prefix), "accept-2026-10-12-2") == ACCEPT_NEW
    assert resume_version(str(prefix), PROBE) == PROBE
    assert resume_version(str(prefix), "latest") == ACCEPT_NEW
    assert resume_version(str(prefix), "accept") == ACCEPT_NEW
    assert resume_version(str(prefix), "2026.10.13") == "2026.10.13"  # refused by the launcher


def test_a_running_status_is_started_only_while_a_build_holds_the_lock(prefix):
    _run(prefix, "episode/wam", ACCEPT_NEW, status=STATUS_SUCCESS)
    path = str(prefix / "episode/wam" / ACCEPT_NEW)
    with step_lock(path, "episode/wam", force_rerun=True):
        assert run_state(path) is RunState.STARTED
    StatusFile(path).write_status(STATUS_RUNNING)  # what a build killed mid-step leaves behind
    assert run_state(path) is RunState.ABANDONED
