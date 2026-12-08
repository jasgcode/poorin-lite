"""The version a dev launch builds at: its date and its count that day, claimed so no two launches share it.

``--version dev`` becomes ``2026-12-08-dev`` for a user's first dev launch of the day, then
``2026-12-08-2-dev``, and ``--version probe-dev`` becomes ``probe-2026-12-08-dev``. Every artifact of
one launch shares its version, which is what lets ``--resume`` take a version without a name.

A launch that builds claims its version with an atomic ``mkdir`` of
``{prefix}/.claims/<user>/<version>``: of two launches racing for one count, one gets it and the other
moves on to the next. A candidate is also skipped when any output under the prefix already carries it,
so a lost claims directory never hands out a version that is in use. A plan computes the next free
version without claiming it.
"""

import itertools
from collections.abc import Iterator
from datetime import date
from pathlib import Path

from repro.execution.artifact import is_mutable_version
from repro.experiment.run_refs import DEV_SUFFIX, DevVersion, collect_runs

CLAIMS_DIR = ".claims"


def dev_label(version: str) -> str | None:
    """The label of a mutable ``--version``: ``None`` for ``dev``, ``probe`` for ``probe-dev``."""
    if not is_mutable_version(version):
        raise ValueError(f"{version!r} is not a mutable version")
    return None if version == "dev" else version.removesuffix(DEV_SUFFIX)


def _candidates(prefix: str, user: str, label: str | None, today: date) -> Iterator[tuple[str, Path]]:
    """Each unused version of the day in count order, with the path that claims it."""
    used = {run.label.rpartition("@")[2] for run in collect_runs(prefix)}
    claims = Path(prefix) / CLAIMS_DIR / user
    for count in itertools.count(1):
        version = str(DevVersion(label, today, count))
        if version not in used:
            yield version, claims / version


def next_dev_version(prefix: str, user: str, label: str | None, today: date) -> str:
    """The version ``user``'s next dev launch with ``label`` would claim on ``today``; claims nothing."""
    return next(version for version, claim in _candidates(prefix, user, label, today) if not claim.exists())


def claim_dev_version(prefix: str, user: str, label: str | None, today: date) -> str:
    """Claim and return the first free version of ``user``'s dev launches with ``label`` on ``today``."""
    for version, claim in _candidates(prefix, user, label, today):
        claim.parent.mkdir(parents=True, exist_ok=True)
        try:
            claim.mkdir()
        except FileExistsError:
            continue
        return version
    raise AssertionError("unreachable: the candidates never run out")
