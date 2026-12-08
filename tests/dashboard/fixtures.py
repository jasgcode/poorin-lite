"""Outputs written the way the runner writes them, for the dashboard tests."""

import json
from pathlib import Path

from repro.evaluation.contract import EvalResult
from repro.execution.artifact import ArtifactRecord, result_type_name, write_record
from repro.execution.step_status import STATUS_SUCCESS, StatusFile
from repro.provenance import Provenance

WHEN = "2026-12-08T06:19:00"


def make_provenance(**fields) -> Provenance:
    base = {
        "tree_hash": "abc1234",
        "base_commit": "9c84fa3",
        "dirty": False,
        "branch": "main",
        "built_by": "ana",
        "created_at": WHEN,
        "commit_subject": "Add the toy",
    }
    return Provenance(**{**base, **fields})


def write_output(
    prefix: Path,
    name: str,
    version: str,
    *,
    deps: tuple[str, ...] = (),
    provenance: Provenance | None = None,
    result_type: str = "",
    result: dict | None = None,
    config: dict | None = None,
    payload: dict | None = None,
) -> str:
    path = prefix / name / version
    write_record(
        ArtifactRecord(
            name=name,
            version=version,
            output_path=str(path),
            deps=list(deps),
            provenance=provenance if provenance is not None else make_provenance(),
            result_type=result_type,
            result=result,
            config=config,
            fingerprint_payload=json.dumps(payload) if payload is not None else None,
            fingerprint="f" * 8 if payload is not None else "",  # a real build records both
        )
    )
    StatusFile(str(path)).write_status(STATUS_SUCCESS)
    return f"{name}@{version}"


def write_evaluation(prefix: Path, run: str, step: int, mse: float, suite: str = "heldout_mse", **kwargs) -> str:
    return write_output(
        prefix,
        f"eval/{run.replace('@', '/')}/{suite}/step-{step}",
        "2026-12-08-2-dev",
        deps=(run,),
        result_type=result_type_name(EvalResult),
        result={"run": run, "step": step, "suite": suite, "metrics": {"eval/mse": mse}, "examples": 64},
        **kwargs,
    )
