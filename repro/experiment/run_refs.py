# Copyright The Marin Authors
# SPDX-License-Identifier: Apache-2.0

"""The runs under the prefix, and short references to one of them.

``NAME@REF`` names a run wherever one is typed (``evaluate``, ``runs show``):

- a full version names itself;
- a dev version without its ``-dev`` (``2026-12-08-2``, ``probe-2026-12-08``) names that dev version;
- ``latest`` names the newest dev run of ``NAME``;
- anything else is a label: ``accept`` names the newest ``accept-<date>[-<count>]-dev`` run.

A dev version is the launch's date and its count that day (:class:`DevVersion`), and "newest" orders
by both.
``NAME`` matches a run's name with or without the user's ``users/<you>/`` namespace. References
resolve once, at the command line; names, fingerprints, and records hold only full versions.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from pathlib import Path, PurePosixPath

from repro.execution.artifact import ArtifactRecord, StartedRecipe, read_record, read_started
from repro.execution.step_status import (
    STATUS_FAILED,
    STATUS_FILENAME,
    STATUS_RUNNING,
    STATUS_SUCCESS,
    lock_is_held,
    read_status,
)
from repro.provenance import Provenance, username_segment
from repro.recorded_time import file_time, recorded_time

# Prefix directories that hold scratch space or claims, not artifacts.
SCRATCH_DIRS = frozenset({"tmp", ".claims"})
DEV_SUFFIX = "-dev"
# A dated dev version: [label-]YYYY-MM-DD[-count]-dev, the count absent for the day's first.
DEV_VERSION = re.compile(r"^(?:(?P<label>.+?)-)?(?P<date>\d{4}-\d{2}-\d{2})(?:-(?P<count>\d+))?-dev$")
LATEST = "latest"
# How many of a name's versions an unknown reference lists.
LISTED_VERSIONS = 10


class RunState(StrEnum):
    BUILT = "built"
    STARTED = "started"
    FAILED = "failed"
    ABANDONED = "abandoned"
    """``RUNNING`` with no build holding the lock: the build died before writing an outcome."""


@dataclass(frozen=True)
class Run:
    """One output under the prefix."""

    label: str
    """``name@version``."""
    path: str
    state: RunState
    record: ArtifactRecord | None
    """``None`` until the build finishes."""
    when: datetime
    started: StartedRecipe | None = None
    """What a build still without a record wrote when it started."""

    @property
    def provenance(self) -> Provenance | None:
        """Where the run came from: its record's provenance, or its launch's while it builds."""
        if self.record is not None:
            return self.record.provenance
        return self.started.provenance if self.started is not None else None

    @property
    def deps(self) -> list[str]:
        """Its inputs as ``name@version``: the record's, or those the build started with."""
        if self.record is not None:
            return self.record.deps
        return self.started.deps if self.started is not None else []


def run_state(output_path: str) -> RunState:
    status = read_status(output_path)
    if status == STATUS_SUCCESS:
        return RunState.BUILT
    if status == STATUS_FAILED:
        return RunState.FAILED
    if status == STATUS_RUNNING and not lock_is_held(output_path):
        return RunState.ABANDONED
    return RunState.STARTED


def _output_dirs(directory: Path, top: bool) -> Iterator[Path]:
    """Directories under ``directory`` that hold an output; an output holds no other output."""
    if (directory / STATUS_FILENAME).exists():
        yield directory
        return
    for entry in sorted(directory.iterdir()):
        if entry.is_dir() and not (top and entry.name in SCRATCH_DIRS):
            yield from _output_dirs(entry, top=False)


def output_versions(prefix: str) -> set[str]:
    """The version of every output under ``prefix``, read from directory names alone."""
    root = Path(prefix)
    return {directory.name for directory in _output_dirs(root, top=True)} if root.exists() else set()


def collect_runs(prefix: str) -> list[Run]:
    """Every output under ``prefix``, newest first."""
    root = Path(prefix)
    if not root.exists():
        return []
    runs = []
    for directory in _output_dirs(root, top=True):
        relative = PurePosixPath(directory.relative_to(root).as_posix())
        path = f"{prefix.rstrip('/')}/{relative}"
        record = read_record(path)
        created = record.provenance.created_at if record is not None and record.provenance is not None else ""
        when = recorded_time(created) if created else file_time((directory / STATUS_FILENAME).stat().st_mtime)
        started = read_started(path) if record is None else None
        runs.append(Run(f"{relative.parent}@{relative.name}", path, run_state(path), record, when, started))
    return sorted(runs, key=lambda r: r.when, reverse=True)


class RunRefError(ValueError):
    """A run reference that names no run, or several."""


@dataclass(frozen=True)
class DevVersion:
    """A dev launch's version: an optional label, the launch's date, and its count that day (from 1)."""

    label: str | None
    date: date
    count: int

    @classmethod
    def parse(cls, version: str) -> "DevVersion | None":
        """The parts of a dated dev version, or ``None`` for any other version."""
        match = DEV_VERSION.match(version)
        if match is None:
            return None
        try:
            day = date.fromisoformat(match["date"])
        except ValueError:
            return None
        count = int(match["count"]) if match["count"] else 1
        if match["count"] and count < 2:
            return None
        return cls(match["label"], day, count)

    @property
    def short(self) -> str:
        """The version without ``-dev``, as a reference names it."""
        parts = [self.label] if self.label else []
        parts.append(self.date.isoformat())
        if self.count > 1:
            parts.append(str(self.count))
        return "-".join(parts)

    def __str__(self) -> str:
        return f"{self.short}{DEV_SUFFIX}"


def _split(label: str) -> tuple[str, str]:
    name, _, version = label.rpartition("@")
    return name, version


def _newest(runs: list[tuple[Run, DevVersion]]) -> list[Run]:
    if not runs:
        return []
    return [max(runs, key=lambda pair: (pair[1].date, pair[1].count))[0]]


def _dev_runs(runs: list[Run]) -> list[tuple[Run, DevVersion]]:
    return [(r, v) for r in runs if (v := DevVersion.parse(_split(r.label)[1])) is not None]


def _matching(runs: list[Run], wanted: str) -> list[Run]:
    """The runs ``wanted`` names among ``runs``: its version exactly, its short form, latest, or a label."""
    exact = [r for r in runs if _split(r.label)[1] in (wanted, f"{wanted}{DEV_SUFFIX}")]
    if exact:
        return exact
    dev = _dev_runs(runs)
    if wanted == LATEST:
        return _newest(dev)
    return _newest([(r, v) for r, v in dev if v.label == wanted])


def resolve_run(prefix: str, ref: str, *, finished_only: bool) -> Run:
    """The run ``ref`` (``NAME@REF``) names under ``prefix``; only built runs when ``finished_only``."""
    name, sep, wanted = ref.rpartition("@")
    if not sep or not name or not wanted:
        raise RunRefError(f"{ref!r} is not NAME@REF")
    names = {name, f"users/{username_segment()}/{name}"}
    runs = [r for r in collect_runs(prefix) if _split(r.label)[0] in names]
    if finished_only:
        runs = [r for r in runs if r.state is RunState.BUILT]
    matches = _matching(runs, wanted)
    if len({_split(r.label)[1] for r in matches}) == 1:
        matches = matches[:1]
    kind = "finished run" if finished_only else "run"
    if not matches:
        versions = sorted((_split(r.label)[1] for r in runs), reverse=True)[:LISTED_VERSIONS]
        raise RunRefError(f"no {kind} {ref}; {name} has the {kind}s {versions}")
    if len(matches) > 1:
        raise RunRefError(f"{ref} names several {kind}s, so pass the full version: {sorted(r.label for r in matches)}")
    return matches[0]


def resume_version(prefix: str, value: str) -> str:
    """The version ``--resume VALUE`` continues: a full version, a dev version's short form, ``latest``,
    or a label, matched against every run under ``prefix`` since ``--resume`` takes no name.

    A sweep's trials share one version, so several runs may carry it. A value that names no dev run
    is returned as given, for the launcher to refuse.
    """
    if value.endswith(DEV_SUFFIX) or DevVersion.parse(f"{value}{DEV_SUFFIX}") is not None:
        return value if value.endswith(DEV_SUFFIX) else f"{value}{DEV_SUFFIX}"
    matches = _matching(collect_runs(prefix), value)
    if not matches:
        return value
    return _split(matches[0].label)[1]
