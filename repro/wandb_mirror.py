"""The W&B mirror of a step's tracked metrics, used when the launch passed ``--wandb PROJECT``.

A W&B run opens on a step's first ``track`` call, so steps that never log make none. It is named
after the artifact (``name@version``), grouped by the launch version, and carries the step's config
and provenance, so W&B leads back to the artifact. Its id derives from ``name@version`` and it
resumes, so ``--resume`` continues the same W&B run. ``{output_path}/wandb.json`` records its link
for the dashboard; the process that opens the run creates that file, so a second process tracking
the same run is refused instead of mirroring it twice. A run a child process opened finishes when
that process exits.

An evaluation writes its scores into the run's summary through W&B's public API, which leaves the
run's state (finished, failed, crashed) as training left it.

``wandb`` is an optional dependency, in the ``wandb`` pixi environment (``pixi run -e wandb ...``), imported
only in :func:`_wandb` when a run opens.
"""

import hashlib
import importlib
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

from pydantic import BaseModel

logger = logging.getLogger(__name__)

WANDB_FILENAME = "wandb.json"


class WandbLink(BaseModel):
    entity: str
    project: str
    run_id: str
    url: str


def _wandb() -> ModuleType:
    """The optional ``wandb`` package, imported only when a launch mirrors to W&B."""
    return importlib.import_module("wandb")


def wandb_run_id(label: str) -> str:
    """A W&B run id for ``name@version``: stable, so a resumed launch continues the same W&B run."""
    return hashlib.sha1(label.encode()).hexdigest()


def _tags(provenance: Mapping[str, Any]) -> list[str]:
    worktree = provenance.get("worktree")
    candidates = (provenance.get("experiment"), provenance.get("branch"), Path(worktree).name if worktree else None)
    return sorted({tag for tag in candidates if tag})


@dataclass
class WandbRun:
    run: Any
    """The ``wandb`` run."""

    def log(self, step: int, metrics: Mapping[str, float]) -> None:
        self.run.log(dict(metrics), step=step)

    def finish(self, *, failed: bool) -> None:
        self.run.finish(exit_code=1 if failed else 0)


def open_run(
    project: str,
    output_path: str,
    label: str,
    job_type: str,
    config: Any,
    provenance: Mapping[str, Any],
) -> WandbRun:
    """Open (or resume) the W&B run of the step at ``output_path`` and record its link there.

    Raises:
        RuntimeError: Another process already mirrors this run.
    """
    link_path = Path(output_path) / WANDB_FILENAME
    try:
        claim = link_path.open("x")
    except FileExistsError:
        raise RuntimeError(
            f"{label} is already mirrored to W&B by another process; track a run from one process "
            "(with DDP, rank 0 only)"
        ) from None
    with claim:
        run_id = wandb_run_id(label)
        try:
            run = _wandb().init(
                project=project,
                name=label,
                group=label.rpartition("@")[2],
                job_type=job_type,
                config={"config": config, "provenance": dict(provenance)},
                tags=_tags(provenance),
                id=run_id,
                resume="allow",
                reinit="create_new",
            )
        except BaseException:
            link_path.unlink()
            raise
        claim.write(WandbLink(entity=run.entity, project=project, run_id=run_id, url=run.url).model_dump_json(indent=2))
    return WandbRun(run)


def read_link(output_path: str) -> WandbLink | None:
    path = Path(output_path) / WANDB_FILENAME
    return WandbLink.model_validate_json(path.read_text()) if path.exists() else None


def write_eval_summary(run_path: str, suite: str, step: int, metrics: Mapping[str, float]) -> None:
    """Write an evaluation's scores into the evaluated run's W&B summary, as ``{suite}/step-{N}/{metric}``."""
    link = read_link(run_path)
    if link is None:
        logger.info("%s has no W&B run, so its evaluation scores stay out of W&B", run_path)
        return
    run = _wandb().Api().run(f"{link.entity}/{link.project}/{link.run_id}")
    run.summary.update({f"{suite}/step-{step}/{name}": value for name, value in metrics.items()})
