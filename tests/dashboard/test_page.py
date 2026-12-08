"""The live page served at / (repro.dashboard.page), rendered by headless Chrome against a real server.

Each test serves a small store and docs checkout, lets the page's script run, and reads the DOM it
leaves, so the assertions are about what a reader sees.
"""

import html
import os
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path

import pytest

import repro.dashboard.server as server_module
from repro.dashboard.page import PAGE
from repro.dashboard.server import Sources, make_server
from repro.recorded_time import now
from tests.dashboard.fixtures import make_provenance, write_evaluation, write_output
from tests.git_repos import init_repo

CHROME = shutil.which("google-chrome") or shutil.which("chromium")
# The page's poll interval (POLL_MS in the page), in seconds.
POLL_SECONDS = 5
pytestmark = pytest.mark.skipif(CHROME is None, reason="needs headless Chrome")

BASELINE = "toy/train/lr=0.05@2026-12-01-dev"
EXPERIMENT = """---
date: {day}
status: open
summary: Does a lower lr win?
baseline: {baseline}
goal: heldout_mse eval/mse lower
---

# Does a lower lr win?

## Log

### {day}
{entry}
"""


@pytest.fixture
def store(tmp_path) -> Path:
    return tmp_path / "store"


@pytest.fixture
def checkout(tmp_path) -> Path:
    repo = init_repo(tmp_path / "repo")
    (repo / "docs" / "experiments").mkdir(parents=True)
    return repo


@pytest.fixture
def serve(store, checkout, tmp_path) -> Iterator[Callable[[], str]]:
    """Start the server; calling the result renders the page and returns the DOM the script left."""
    server = make_server(Sources(prefixes=(str(store),), checkout=checkout), port=0, allowed_hosts=frozenset())
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_address[1]}/"

    def render(*flags: str, browser_tz: str | None = None) -> str:
        profile = tmp_path / f"chrome-{time.monotonic_ns()}"
        timing = flags or ("--virtual-time-budget=3000",)
        args = [CHROME, "--headless=new", "--disable-gpu", f"--user-data-dir={profile}", *timing, "--dump-dom", url]
        env = {**os.environ, "TZ": browser_tz} if browser_tz else None
        return subprocess.run(args, capture_output=True, text=True, timeout=60, check=True, env=env).stdout

    yield render
    server.shutdown()
    server.server_close()


def _ago(minutes: int) -> str:
    return (now() - timedelta(minutes=minutes)).isoformat(timespec="seconds")


def _section(dom: str, element_id: str) -> str:
    """The text of the element with ``element_id``, tags removed."""
    start = dom.index(f'id="{element_id}"')
    end = dom.index("</section>", start)
    return html.unescape(re.sub(r"<[^>]+>", " ", dom[start:end]))


def _experiment_with_runs(store: Path, checkout: Path, entry: str) -> str:
    """An experiment with a baseline and a goal, its baseline, and one new run scored on the goal."""
    today = now().date().isoformat()
    doc = EXPERIMENT.format(day=today, baseline=BASELINE, entry=entry)
    (checkout / "docs" / "experiments" / "toy-lr.md").write_text(doc)
    data = write_output(store, "toy/data", "2026.12.01", provenance=make_provenance(created_at=_ago(900)))
    baseline_provenance = make_provenance(created_at=_ago(600))
    write_output(store, "toy/train/lr=0.05", "2026-12-01-dev", deps=(data,), provenance=baseline_provenance)
    run_provenance = make_provenance(created_at=_ago(30), experiment="toy-lr")
    run = write_output(store, "toy/train/lr=0.02", "dev-run", deps=(data,), provenance=run_provenance)
    write_evaluation(store, BASELINE, 200, 0.0131, provenance=make_provenance(created_at=_ago(590)))
    write_evaluation(store, run, 200, 0.0102, provenance=make_provenance(created_at=_ago(20)))
    return run


def test_the_page_requests_only_its_own_server():
    assert re.search(r"""(src|href)\s*=\s*["']?https?:""", PAGE) is None
    assert re.search(r"""fetch\(\s*["'`]https?:""", PAGE) is None
    assert "@import" not in PAGE


def test_an_empty_store_says_no_runs_yet(serve):
    assert "No runs yet" in serve()


def test_a_new_run_is_listed_as_changed(serve, store):
    write_output(store, "data/a", "2026.12.08", provenance=make_provenance(created_at=_ago(10)))
    assert "data/a@2026.12.08" in _section(serve(), "changed")


def test_a_browser_in_another_time_zone_sees_the_same_changes(serve, store):
    # A phone on the tailnet may be 20 hours ahead of the machine serving the page; a run from 10
    # hours ago is still within the last day for both.
    write_output(store, "data/a", "2026.12.08", provenance=make_provenance(created_at=_ago(600)))
    assert "data/a@2026.12.08" in _section(serve(browser_tz="Pacific/Kiritimati"), "changed")


def test_recorded_text_is_shown_as_text_never_parsed_as_html(serve, store):
    write_output(
        store, "data/<img src=x onerror=alert(1)>", "2026.12.08", provenance=make_provenance(created_at=_ago(5))
    )
    dom = serve()
    assert "<img src=x" not in dom
    assert "<img src=x onerror=alert(1)>" in _section(dom, "changed")


def test_a_result_with_no_prediction_says_there_is_none_to_check(serve, store, checkout):
    _experiment_with_runs(store, checkout, "Tried a lower lr.")
    worked = _section(serve(), "worked")
    assert "better than the baseline" in worked
    assert "no prediction to check" in worked


def test_a_result_names_the_step_the_baseline_was_scored_at(serve, store, checkout):
    _experiment_with_runs(store, checkout, "Expected: better. A lower lr should help.")
    worked = _section(serve(), "worked")
    assert "baseline 0.01310 at step 200" in worked
    assert "no prediction to check" not in worked


def test_a_slow_poll_is_never_overlapped_by_the_next(store, checkout, tmp_path, monkeypatch):
    """The page polls every 5 seconds; while a state request is still pending, no second one starts."""
    first_started = threading.Event()
    second_started = threading.Event()
    release_first = threading.Event()
    real_state_json = server_module.state_json

    def held_state_json(*args, **kwargs):
        if first_started.is_set():
            second_started.set()
        else:
            first_started.set()
            release_first.wait(timeout=30)
        return real_state_json(*args, **kwargs)

    monkeypatch.setattr(server_module, "state_json", held_state_json)
    server = make_server(Sources(prefixes=(str(store),), checkout=checkout), port=0, allowed_hosts=frozenset())
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    args = [CHROME, "--headless=new", "--disable-gpu", f"--user-data-dir={tmp_path / 'chrome'}", url]
    with subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as chrome:
        try:
            assert first_started.wait(timeout=30), "the page never polled"
            # One poll interval and a margin: a page on a fixed timer would start its second poll now.
            overlapped = second_started.wait(timeout=POLL_SECONDS + 1.5)
            release_first.set()
        finally:
            chrome.kill()
            release_first.set()
            server.shutdown()
            server.server_close()
    assert not overlapped
