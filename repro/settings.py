"""The settings a project changes when it starts from this template, in one place."""

import os
from pathlib import Path

from repro.git import main_checkout

PREFIX_ENV = "REPRO_PREFIX"
DEFAULT_PREFIX = "artifacts"
# Dev launches save uncommitted code as commits under this ref namespace, one ref per commit, so
# `git gc` keeps them.
SNAPSHOT_REF_PREFIX = "refs/repro/snapshots/"
# Keeps the commit each launch built from, so a rebase, a jj rewrite or garbage collection cannot
# lose a run's code. jj imports only refs/heads and refs/tags, so these never show in `jj log`.
BASE_REF_PREFIX = "refs/repro/bases/"
# Every snapshot's author and committer: a snapshot needs no Git identity on the machine, and one
# state gives one commit on any machine. The record's ``built_by`` names who ran it.
SNAPSHOT_AUTHOR_NAME = "repro snapshot"
SNAPSHOT_AUTHOR_EMAIL = "snapshot@repro.invalid"


def prefix() -> str:
    """The directory every artifact lives under, made absolute: ``$REPRO_PREFIX``, else ``artifacts/``
    in the main checkout of the repository the process runs in (shared by its linked worktrees), else
    ``./artifacts`` outside Git."""
    if PREFIX_ENV in os.environ:
        return os.path.abspath(os.environ[PREFIX_ENV])
    checkout = main_checkout(Path.cwd())
    return str(checkout / DEFAULT_PREFIX) if checkout is not None else os.path.abspath(DEFAULT_PREFIX)
