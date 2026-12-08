"""The dashboard server: the page and its JSON, read fresh on each request (repro.dashboard.server)."""

import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from repro.dashboard.server import Sources, make_server
from repro.git import worktree_tops
from tests.dashboard.fixtures import make_provenance, write_output
from tests.git_repos import add_worktree, init_repo

TAILNET_NAME = "gpu-box.tail1234.ts.net"
EXPERIMENT = "---\ndate: 2026-12-08\nstatus: open\nsummary: {summary}\n---\n\n# Q\n\n## Log\n\n{log}"


@pytest.fixture
def checkout(tmp_path) -> Path:
    repo = init_repo(tmp_path / "repo")
    (repo / "docs" / "experiments").mkdir(parents=True)
    return repo


@pytest.fixture
def stores(tmp_path) -> tuple[Path, Path]:
    return tmp_path / "here", tmp_path / "there"


@pytest.fixture
def base_url(checkout, stores) -> Iterator[str]:
    sources = Sources(prefixes=tuple(str(s) for s in stores), checkout=checkout)
    server = make_server(sources, port=0, allowed_hosts=frozenset({TAILNET_NAME}))
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def _get(url: str) -> dict:
    with urllib.request.urlopen(url) as response:
        return json.loads(response.read())


def _status(url: str, method: str = "GET", headers: dict[str, str] | None = None) -> int:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method=method, headers=headers or {})) as response:
            return response.status
    except urllib.error.HTTPError as e:
        return e.code


def _experiment(docs: Path, slug: str, summary: str, log: str = "") -> None:
    (docs / "experiments" / f"{slug}.md").write_text(EXPERIMENT.format(summary=summary, log=log))


def test_state_lists_runs_from_every_prefix_and_groups_by_host(base_url, stores):
    here, there = stores
    write_output(here, "data/a", "2026.12.08", provenance=make_provenance(host="laptop"))
    write_output(there, "data/b", "2026.12.08", provenance=make_provenance(host="gpu-box"))
    graph = _get(f"{base_url}/api/state")["graph"]
    assert {node["id"] for node in graph["nodes"]} == {"data/a@2026.12.08", "data/b@2026.12.08"}
    assert {group["place"] for group in graph["groups"]} == {"main checkout on laptop", "main checkout on gpu-box"}


def test_one_host_is_not_named(base_url, stores):
    write_output(stores[0], "data/a", "2026.12.08", provenance=make_provenance(host="laptop"))
    assert [group["place"] for group in _get(f"{base_url}/api/state")["graph"]["groups"]] == ["main checkout"]


def test_metrics_returns_a_runs_points(base_url, stores):
    write_output(stores[1], "train/a", "2026.12.08")
    (stores[1] / "train/a/2026.12.08/metrics.jsonl").write_text(
        '{"step": 50, "time": "2026-12-08T06:19:00", "metrics": {"train/mse": 0.2}}\n'
    )
    points = _get(f"{base_url}/api/metrics?run=train/a@2026.12.08")["points"]
    assert [(p["step"], p["metrics"]) for p in points] == [(50, {"train/mse": 0.2})]


def test_an_unknown_run_is_404(base_url):
    assert _status(f"{base_url}/api/metrics?run=nothing@1") == 404
    assert _status(f"{base_url}/nowhere") == 404


def test_the_server_refuses_post(base_url):
    assert _status(f"{base_url}/api/state", method="POST") == 405


def test_the_page_is_served(base_url):
    with urllib.request.urlopen(f"{base_url}/") as response:
        assert response.headers["Content-Type"].startswith("text/html")
        assert b"<!doctype html>" in response.read().lower()


def test_the_server_binds_localhost_only(checkout, stores):
    server = make_server(Sources(prefixes=(str(stores[0]),), checkout=checkout), port=0, allowed_hosts=frozenset())
    try:
        assert server.server_address[0] == "127.0.0.1"
    finally:
        server.server_close()


def test_worktree_docs_are_read_only_when_asked(base_url, checkout, tmp_path):
    worktree = add_worktree(checkout, tmp_path / "feature-x", "feature-x")
    (worktree / "docs" / "experiments").mkdir(parents=True)
    _experiment(worktree / "docs", "probe", "Only in the worktree")
    assert [e["slug"] for e in _get(f"{base_url}/api/state?worktrees=0")["experiments"]] == []
    (listed,) = _get(f"{base_url}/api/state?worktrees=1")["experiments"]
    assert (listed["slug"], listed["source"]) == ("probe", "worktree ../feature-x")


def test_the_copy_with_the_newest_log_entry_wins(base_url, checkout, tmp_path):
    _experiment(checkout / "docs", "toy-lr", "Main copy", "### 2026-12-07\nExpected: better. x\n")
    worktree = add_worktree(checkout, tmp_path / "feature-x", "feature-x")
    (worktree / "docs" / "experiments").mkdir(parents=True)
    _experiment(worktree / "docs", "toy-lr", "Worktree copy", "### 2026-12-07\n\n### 2026-12-08\nSaw it.\n")
    (main_only,) = _get(f"{base_url}/api/state?worktrees=0")["experiments"]
    (merged,) = _get(f"{base_url}/api/state?worktrees=1")["experiments"]
    assert (main_only["summary"], merged["summary"]) == ("Main copy", "Worktree copy")


def test_state_reads_new_runs_without_a_restart(base_url, stores):
    assert _get(f"{base_url}/api/state")["graph"]["nodes"] == []
    write_output(stores[0], "data/a", "2026.12.08")
    assert len(_get(f"{base_url}/api/state")["graph"]["nodes"]) == 1


def test_catch_up_is_judged_since_the_given_time(base_url, stores):
    write_output(stores[0], "data/a", "2026.12.08", provenance=make_provenance(created_at="2026-12-08T09:00:00"))
    early = _get(f"{base_url}/api/state?since=2026-12-08T08:00:00")["catch_up"]["changed"]
    late = _get(f"{base_url}/api/state?since=2026-12-08T10:00:00")["catch_up"]["changed"]
    assert ([c["label"] for c in early], late) == (["data/a@2026.12.08"], [])


def test_worktree_tops_lists_linked_worktrees_only(checkout, tmp_path):
    worktree = add_worktree(checkout, tmp_path / "feature-x", "feature-x")
    assert worktree_tops(checkout) == [worktree.resolve()]


def test_an_unknown_run_never_echoes_the_request_into_the_response(base_url):
    request = f"{base_url}/api/metrics?run=x%0d%0aX-Injected:%201%0d%0a%0d%0a<script>"
    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(request)
    assert error.value.code == 404
    assert "X-Injected" not in error.value.headers
    assert b"<script>" not in error.value.read()


def test_an_unreadable_doc_is_a_server_error_that_names_it(base_url, checkout):
    (checkout / "docs" / "experiments" / "broken.md").write_text("---\ndate: [\n---\n")
    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(f"{base_url}/api/state")
    assert error.value.code == 500
    assert "broken.md" in error.value.read().decode()


def test_a_diverged_metric_is_sent_as_valid_json_null(base_url, stores):
    write_output(stores[0], "train/a", "2026.12.08")
    (stores[0] / "train/a/2026.12.08/metrics.jsonl").write_text(
        '{"step": 50, "time": "2026-12-08T06:19:00", "metrics": {"loss": NaN}}\n'
    )
    with urllib.request.urlopen(f"{base_url}/api/metrics?run=train/a@2026.12.08") as response:
        body = response.read().decode()
    assert json.loads(body, parse_constant=lambda name: pytest.fail(f"{name} is not JSON"))["points"][0]["metrics"] == {
        "loss": None
    }


def test_a_request_for_another_host_name_is_refused(base_url):
    # A page on evil.example whose name resolves to this machine (DNS rebinding) sends its own name.
    assert _status(f"{base_url}/api/state", headers={"Host": "evil.example:8765"}) == 403


def test_a_forwarded_request_for_another_host_name_is_refused(base_url):
    assert _status(f"{base_url}/api/state", headers={"X-Forwarded-Host": "evil.example"}) == 403


def test_an_allowed_name_and_localhost_are_served(base_url):
    port = base_url.rpartition(":")[2]
    assert _status(f"{base_url}/api/state", headers={"Host": TAILNET_NAME}) == 200
    assert _status(f"{base_url}/api/state", headers={"X-Forwarded-Host": TAILNET_NAME}) == 200
    assert _status(f"{base_url}/api/state", headers={"Host": f"localhost:{port}"}) == 200


def test_catch_up_compares_instants_across_time_zones(base_url, stores):
    # 09:00 in San Francisco is 17:00 UTC; 09:00 in Berlin is 08:00 UTC.
    west = make_provenance(created_at="2026-12-08T09:00:00-08:00")
    east = make_provenance(created_at="2026-12-08T09:00:00+01:00")
    write_output(stores[0], "data/west", "2026.12.08", provenance=west)
    write_output(stores[0], "data/east", "2026.12.08", provenance=east)
    changed = _get(f"{base_url}/api/state?since=2026-12-08T16:30:00Z")["catch_up"]["changed"]
    assert [c["label"] for c in changed] == ["data/west@2026.12.08"]


def test_a_time_recorded_without_an_offset_is_read_as_local_time(base_url, stores):
    local_nine = datetime(2026, 12, 8, 9, 0).astimezone()
    write_output(stores[0], "data/a", "2026.12.08", provenance=make_provenance(created_at="2026-12-08T09:00:00"))
    since = (local_nine - timedelta(minutes=30)).astimezone(UTC).isoformat()
    changed = _get(f"{base_url}/api/state?since={urllib.parse.quote(since)}")["catch_up"]["changed"]
    assert [c["label"] for c in changed] == ["data/a@2026.12.08"]
