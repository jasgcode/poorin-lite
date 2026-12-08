"""The dashboard: every output under the prefix as a directed graph (repro.dashboard)."""

from pathlib import Path

import pytest

from repro.dashboard.graph import (
    CodeSource,
    DashboardData,
    ExperimentInfo,
    NodeKind,
    dashboard_data,
)
from repro.execution.artifact import write_started_recipe
from repro.execution.step_status import STATUS_RUNNING, STATUS_SUCCESS, StatusFile
from repro.experiment.run_refs import collect_runs
from repro.wandb_mirror import WANDB_FILENAME, WandbLink
from tests.dashboard.fixtures import make_provenance, write_evaluation, write_output


@pytest.fixture
def prefix(tmp_path) -> Path:
    return tmp_path / "prefix"


@pytest.fixture
def toy(prefix) -> dict[str, str]:
    data = write_output(prefix, "users/ana/toy-regression/data", "2026-12-08-dev")
    run = write_output(
        prefix, "users/ana/toy-regression/train/lr=0.1", "2026-12-08-dev", deps=(data,), config={"lr": 0.1}
    )
    evaluation = write_evaluation(prefix, run, 200, 0.0131)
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


def test_a_caption_drops_the_user_namespace_and_an_evaluation_shows_its_score(prefix, toy):
    nodes = _nodes(_data(prefix))
    assert (nodes[toy["run"]].short, nodes[toy["run"]].detail) == ("toy-regression/train/lr=0.1", "2026-12-08-dev")
    evaluation = nodes[toy["evaluation"]]
    assert (evaluation.short, evaluation.detail) == ("heldout_mse step 200", "eval/mse 0.0131")


def test_main_checkout_worktree_and_uncommitted_are_distinct_sources(prefix):
    main = write_output(prefix, "a", "2026.12.08")
    linked = write_output(
        prefix, "b", "2026.12.08", provenance=make_provenance(branch="feature-x", worktree="/w/feature-x")
    )
    dirty = write_output(prefix, "c", "2026.12.08", provenance=make_provenance(dirty=True, uncommitted=("M  f.py",)))
    unknown = write_output(prefix, "d", "2026.12.08", provenance=make_provenance(base_commit=""))
    nodes = _nodes(_data(prefix))
    assert [nodes[label].source for label in (main, linked, dirty, unknown)] == [
        CodeSource.MAIN_CHECKOUT,
        CodeSource.WORKTREE,
        CodeSource.UNCOMMITTED,
        CodeSource.UNKNOWN,
    ]


def test_groups_put_the_main_checkout_first_and_name_each_place(prefix):
    write_output(prefix, "z", "2026.12.08", provenance=make_provenance(branch="probe", worktree="/w/probe"))
    write_output(prefix, "y", "2026.12.08", provenance=make_provenance(branch="feature-x", worktree="/w/feature-x"))
    write_output(prefix, "x", "2026.12.08")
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
    top = write_output(prefix, "data/b", "2026.12.08")
    bottom = write_output(prefix, "data/c", "2026.12.08")
    from_bottom = write_output(prefix, "train/a", "2026.12.08", deps=(bottom,))
    from_top = write_output(prefix, "train/z", "2026.12.08", deps=(top,))
    nodes = _nodes(_data(prefix))
    assert nodes[top].y < nodes[bottom].y
    assert nodes[from_top].y < nodes[from_bottom].y


def test_numbered_outputs_stack_in_numeric_order(prefix):
    data = write_output(prefix, "data", "2026.12.08")
    steps = [write_output(prefix, f"eval/step-{n}", "2026.12.08", deps=(data,)) for n in (200, 50, 100)]
    nodes = _nodes(_data(prefix))
    assert sorted(steps, key=lambda label: nodes[label].y) == [
        "eval/step-50@2026.12.08",
        "eval/step-100@2026.12.08",
        "eval/step-200@2026.12.08",
    ]


def test_an_output_without_a_record_is_in_unknown_code(prefix):
    path = prefix / "started" / "2026.12.08"
    path.mkdir(parents=True)
    StatusFile(str(path)).write_status(STATUS_SUCCESS)
    data = _data(prefix)
    (node,) = data.nodes
    assert node.source is CodeSource.UNKNOWN
    assert [group.place for group in data.groups] == ["unknown code"]


def test_an_old_token_version_is_drawn_like_any_version(prefix):
    label = write_output(prefix, "users/ana/toy/train", "20261208-061927-937b-dev")
    node = _nodes(_data(prefix))[label]
    assert (node.short, node.detail) == ("toy/train", "20261208-061927-937b-dev")


def test_a_run_panel_lists_its_evaluations_in_step_order(prefix, toy):
    write_evaluation(prefix, toy["run"], 100, 0.0142)
    panel = _nodes(_data(prefix))[toy["run"]].panel
    assert panel.evaluations is not None
    assert panel.evaluations.metrics == ("eval/mse",)
    assert [(row.suite, row.step, row.values) for row in panel.evaluations.rows] == [
        ("heldout_mse", 100, ("0.0142",)),
        ("heldout_mse", 200, ("0.0131",)),
    ]
    assert "lr: 0.1" in (panel.config_yaml or "")


def test_a_panel_carries_recorded_text_as_plain_text(prefix):
    label = write_output(prefix, "a", "2026.12.08", provenance=make_provenance(note="</script><b>x"))
    facts = dict((fact.name, fact.value) for fact in _nodes(_data(prefix))[label].panel.facts)
    assert facts["Note"] == "</script><b>x"


def test_a_panel_links_its_wandb_run(prefix, toy):
    run_dir = prefix / toy["run"].replace("@", "/")
    (run_dir / WANDB_FILENAME).write_text(
        WandbLink(entity="x", project="toy", run_id="abc", url="https://wandb.ai/x/toy/runs/abc").model_dump_json()
    )
    assert _nodes(_data(prefix))[toy["run"]].panel.wandb_url == "https://wandb.ai/x/toy/runs/abc"
    assert _nodes(_data(prefix))[toy["data"]].panel.wandb_url is None


def test_experiments_come_from_provenance_with_their_docs(prefix):
    write_output(prefix, "a", "2026.12.08", provenance=make_provenance(experiment="toy-lr"))
    write_output(prefix, "b", "2026.12.08", provenance=make_provenance(experiment="undocumented"))
    docs = [ExperimentInfo("toy-lr", "Does a lower lr win?", "open")]
    experiments = _data(prefix, docs).experiments
    assert experiments == (
        ExperimentInfo("toy-lr", "Does a lower lr win?", "open"),
        ExperimentInfo("undocumented", "", None),
    )


def test_a_run_still_building_is_drawn_from_its_inputs(prefix, toy):
    path = prefix / "users/ana/toy-regression/train/lr=0.2/2026-12-08-dev"
    path.mkdir(parents=True)
    StatusFile(str(path)).write_status(STATUS_RUNNING)
    write_started_recipe(str(path), "abc", "{}", None, [toy["data"]])
    label = "users/ana/toy-regression/train/lr=0.2@2026-12-08-dev"
    data = _data(prefix)
    assert (toy["data"], label) in {(edge.source, edge.target) for edge in data.edges}
    assert _nodes(data)[label].kind is NodeKind.RUN


def test_a_diverged_evaluation_score_is_left_out_not_fatal(prefix, toy):
    diverged = write_evaluation(prefix, toy["run"], 300, float("nan"))
    node = _nodes(_data(prefix))[diverged]
    assert node.detail == ""
