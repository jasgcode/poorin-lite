"""The dashboard: every output under the prefix as a directed graph (repro.dashboard)."""

import re
from datetime import datetime
from pathlib import Path

import pytest

from repro.dashboard import (
    CodeSource,
    DashboardData,
    ExperimentInfo,
    NodeKind,
    dashboard_data,
    render_dashboard,
    write_dashboard,
)
from repro.evaluation.contract import EvalResult
from repro.execution.artifact import ArtifactRecord, result_type_name, write_record
from repro.execution.step_status import STATUS_SUCCESS, StatusFile
from repro.experiment.run_refs import collect_runs
from repro.provenance import Provenance

WHEN = "2026-12-08T06:19:00"


def _provenance(**fields) -> Provenance:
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


def _output(
    prefix: Path,
    name: str,
    version: str,
    *,
    deps: tuple[str, ...] = (),
    provenance: Provenance | None = None,
    result_type: str = "",
    result: dict | None = None,
    config: dict | None = None,
) -> str:
    path = prefix / name / version
    write_record(
        ArtifactRecord(
            name=name,
            version=version,
            output_path=str(path),
            deps=list(deps),
            provenance=provenance if provenance is not None else _provenance(),
            result_type=result_type,
            result=result,
            config=config,
        )
    )
    StatusFile(str(path)).write_status(STATUS_SUCCESS)
    return f"{name}@{version}"


def _evaluation(prefix: Path, run: str, step: int, mse: float, **kwargs) -> str:
    return _output(
        prefix,
        f"eval/{run.replace('@', '/')}/heldout_mse/step-{step}",
        "2026-12-08-2-dev",
        deps=(run,),
        result_type=result_type_name(EvalResult),
        result={"run": run, "step": step, "suite": "heldout_mse", "metrics": {"eval/mse": mse}, "examples": 64},
        **kwargs,
    )


@pytest.fixture
def prefix(tmp_path) -> Path:
    return tmp_path / "prefix"


@pytest.fixture
def toy(prefix) -> dict[str, str]:
    data = _output(prefix, "users/ana/toy-regression/data", "2026-12-08-dev")
    run = _output(prefix, "users/ana/toy-regression/train/lr=0.1", "2026-12-08-dev", deps=(data,), config={"lr": 0.1})
    evaluation = _evaluation(prefix, run, 200, 0.0131)
    return {"data": data, "run": run, "evaluation": evaluation}


def _data(prefix: Path, experiments: list[ExperimentInfo] | None = None) -> DashboardData:
    return dashboard_data(collect_runs(str(prefix)), experiments or [])


def _nodes(data: DashboardData) -> dict:
    return {node.id: node for node in data.nodes}


def test_inputs_become_edges_into_the_outputs_that_used_them(prefix, toy):
    edges = {(edge.source, edge.target) for edge in _data(prefix).edges}
    assert edges == {(toy["data"], toy["run"]), (toy["run"], toy["evaluation"])}


def test_kinds_are_data_run_and_evaluation(prefix, toy):
    nodes = _nodes(_data(prefix))
    assert [nodes[toy[key]].kind for key in ("data", "run", "evaluation")] == [
        NodeKind.DATA,
        NodeKind.RUN,
        NodeKind.EVALUATION,
    ]


def test_a_short_label_drops_the_user_namespace_and_an_evaluation_shows_its_score(prefix, toy):
    nodes = _nodes(_data(prefix))
    assert nodes[toy["run"]].short == "toy-regression/train/lr=0.1@2026-12-08-dev"
    assert nodes[toy["evaluation"]].short == "heldout_mse step 200 · eval/mse 0.0131"


def test_main_checkout_worktree_and_uncommitted_are_distinct_sources(prefix):
    main = _output(prefix, "a", "2026.12.08")
    linked = _output(prefix, "b", "2026.12.08", provenance=_provenance(branch="feature-x", worktree="/w/feature-x"))
    dirty = _output(prefix, "c", "2026.12.08", provenance=_provenance(dirty=True, uncommitted=("M  f.py",)))
    unknown = _output(prefix, "d", "2026.12.08", provenance=_provenance(base_commit=""))
    nodes = _nodes(_data(prefix))
    assert [nodes[label].source for label in (main, linked, dirty, unknown)] == [
        CodeSource.MAIN_CHECKOUT,
        CodeSource.WORKTREE,
        CodeSource.UNCOMMITTED,
        CodeSource.UNKNOWN,
    ]


def test_groups_put_the_main_checkout_first_and_name_each_place(prefix):
    _output(prefix, "z", "2026.12.08", provenance=_provenance(branch="probe", worktree="/w/probe"))
    _output(prefix, "y", "2026.12.08", provenance=_provenance(branch="feature-x", worktree="/w/feature-x"))
    _output(prefix, "x", "2026.12.08")
    groups = _data(prefix).groups
    assert [(group.branch, group.place) for group in groups] == [
        ("main", "main checkout"),
        ("feature-x", "worktree ../feature-x"),
        ("probe", "worktree ../probe"),
    ]
    assert groups[0].top < groups[1].top < groups[2].top


def test_columns_follow_depth(prefix, toy):
    nodes = _nodes(_data(prefix))
    assert nodes[toy["data"]].x < nodes[toy["run"]].x < nodes[toy["evaluation"]].x


def test_nodes_within_a_column_follow_their_inputs(prefix):
    # Named so that alphabetical order would cross the edges.
    top = _output(prefix, "data/b", "2026.12.08")
    bottom = _output(prefix, "data/c", "2026.12.08")
    from_bottom = _output(prefix, "train/a", "2026.12.08", deps=(bottom,))
    from_top = _output(prefix, "train/z", "2026.12.08", deps=(top,))
    nodes = _nodes(_data(prefix))
    assert nodes[top].y < nodes[bottom].y
    assert nodes[from_top].y < nodes[from_bottom].y


def test_an_output_without_a_record_is_in_unknown_code(prefix):
    path = prefix / "started" / "2026.12.08"
    path.mkdir(parents=True)
    StatusFile(str(path)).write_status(STATUS_SUCCESS)
    data = _data(prefix)
    (node,) = data.nodes
    assert node.source is CodeSource.UNKNOWN
    assert [group.place for group in data.groups] == ["unknown code"]


def test_an_old_token_version_is_drawn_like_any_version(prefix):
    label = _output(prefix, "users/ana/toy/train", "20261208-061927-937b-dev")
    assert _nodes(_data(prefix))[label].short == "toy/train@20261208-061927-937b-dev"


def test_recorded_html_is_escaped(prefix):
    _output(prefix, "a", "2026.12.08", provenance=_provenance(note="</script><b>x"), config={"v": "<img src=x>"})
    page = render_dashboard(_data(prefix), datetime(2026, 12, 8, 6, 31))
    assert "</script><b>x" not in page
    assert "<img src=x>" not in page


def test_a_run_panel_lists_its_evaluations(prefix, toy):
    _evaluation(prefix, toy["run"], 100, 0.0142)
    panel = _nodes(_data(prefix))[toy["run"]].panel_html
    assert "heldout_mse" in panel and "0.0142" in panel and "0.0131" in panel
    assert panel.index(">100<") < panel.index(">200<")
    assert "lr: 0.1" in panel


def test_experiments_come_from_provenance_with_their_docs(prefix):
    _output(prefix, "a", "2026.12.08", provenance=_provenance(experiment="toy-lr"))
    _output(prefix, "b", "2026.12.08", provenance=_provenance(experiment="undocumented"))
    docs = [ExperimentInfo("toy-lr", "Does a lower lr win?", "open")]
    experiments = _data(prefix, docs).experiments
    assert experiments == (
        ExperimentInfo("toy-lr", "Does a lower lr win?", "open"),
        ExperimentInfo("undocumented", "", None),
    )


def test_the_page_makes_no_network_request(prefix, toy):
    page = render_dashboard(_data(prefix), datetime(2026, 12, 8, 6, 31))
    assert re.search(r"""(src|href)\s*=\s*["']?https?:""", page) is None
    assert "@import" not in page


def test_an_empty_prefix_renders_a_page_that_says_no_runs_yet(prefix):
    page = render_dashboard(_data(prefix), datetime(2026, 12, 8, 6, 31))
    assert "No runs yet" in page


def test_write_dashboard_writes_the_page_into_the_prefix(prefix, toy):
    path = write_dashboard(str(prefix), None)
    assert path == prefix / "dashboard.html"
    assert "toy-regression/train/lr=0.1@2026-12-08-dev" in path.read_text()
