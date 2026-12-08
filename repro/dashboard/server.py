"""The dashboard server: a read-only HTTP server on this machine, shared on the tailnet with ``tailscale serve``.

Every request reads the artifact stores and the experiment docs again, so the page is always current
and nothing is cached or written. Routes (GET only; anything else is 405):

- ``/``: the page.
- ``/api/state?since=ISO&worktrees=0|1``: the graph, the catch-up view since ``since`` (default the
  last day), and the experiments, as JSON.
- ``/api/metrics?run=NAME@VERSION``: the points that run tracked.

A request must name this machine (``127.0.0.1`` or ``localhost``) or an allowed host, such as the
tailnet name ``tailscale serve`` forwards for, in ``Host`` and in ``X-Forwarded-Host`` when present.
Anything else is 403: a website whose name an attacker points at this machine (DNS rebinding) sends
its own name, so it can't read the stores through a visitor's browser.

Experiments come from the main checkout's ``docs/``; ``worktrees=1`` also reads each linked
worktree's, and an experiment found in several places uses the copy with the newest Log entry.
"""

import dataclasses
import json
import logging
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from repro.dashboard.catch_up import catch_up
from repro.dashboard.graph import ExperimentInfo, dashboard_data, eval_result
from repro.dashboard.metrics import read_metrics
from repro.dashboard.page import PAGE
from repro.docs import DOCS_DIR, Experiment, read_experiments
from repro.experiment.run_refs import Run, collect_runs
from repro.git import worktree_tops
from repro.recorded_time import now as current_time
from repro.recorded_time import recorded_time

logger = logging.getLogger(__name__)

DEFAULT_PORT = 8765
HOST = "127.0.0.1"
LOCAL_NAMES = frozenset({HOST, "localhost"})
DEFAULT_WINDOW = timedelta(days=1)
MAIN_CHECKOUT = "main checkout"


@dataclass(frozen=True)
class Sources:
    """What the server reads: the artifact stores, and the checkout whose docs (and worktrees' docs) it reads."""

    prefixes: tuple[str, ...]
    checkout: Path | None


@dataclass(frozen=True)
class SourcedExperiment:
    experiment: Experiment
    source: str
    """``main checkout`` or ``worktree ../NAME``."""


def _runs(sources: Sources) -> list[Run]:
    runs = [run for prefix in sources.prefixes for run in collect_runs(prefix)]
    return sorted(runs, key=lambda run: run.when, reverse=True)


def _docs_experiments(docs: Path, source: str) -> list[SourcedExperiment]:
    return [SourcedExperiment(e, source) for e in read_experiments(docs)] if (docs / "experiments").is_dir() else []


def experiments(sources: Sources, *, include_worktrees: bool) -> list[SourcedExperiment]:
    """The main checkout's experiments, plus the worktrees' when asked; the newest Log wins a slug."""
    if sources.checkout is None:
        return []
    found = _docs_experiments(sources.checkout / DOCS_DIR, MAIN_CHECKOUT)
    if include_worktrees:
        for top in worktree_tops(sources.checkout):
            found += _docs_experiments(top / DOCS_DIR, f"worktree ../{top.name}")
    chosen: dict[str, SourcedExperiment] = {}
    for sourced in found:  # main checkout first, so it keeps a tie
        current = chosen.get(sourced.experiment.slug)
        if current is None or _newest_entry(sourced.experiment) > _newest_entry(current.experiment):
            chosen[sourced.experiment.slug] = sourced
    return sorted(chosen.values(), key=lambda sourced: sourced.experiment.slug)


def _newest_entry(experiment: Experiment) -> date:
    return max((entry.date for entry in experiment.log), default=date.min)


def _json_default(value: object) -> Any:
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    raise TypeError(f"{type(value).__name__} is not JSON serializable")


def _plain(value: object) -> Any:
    """``value`` (dataclasses, enums, dates) as plain JSON values."""
    return json.loads(json.dumps(value, default=_json_default))


def _experiment_json(sourced: SourcedExperiment) -> dict[str, Any]:
    experiment = sourced.experiment
    goal = experiment.goal
    return {
        "slug": experiment.slug,
        "summary": experiment.summary,
        "status": experiment.status,
        "source": sourced.source,
        "baseline": experiment.baseline,
        "goal": f"{goal.suite} {goal.metric} {goal.direction}" if goal is not None else None,
    }


def _infos(sourced: Sequence[SourcedExperiment]) -> list[ExperimentInfo]:
    return [ExperimentInfo(s.experiment.slug, s.experiment.summary, s.experiment.status) for s in sourced]


def state_json(sources: Sources, *, since: datetime, now: datetime, include_worktrees: bool) -> dict[str, Any]:
    """Everything the page shows, read fresh."""
    runs = _runs(sources)
    sourced = experiments(sources, include_worktrees=include_worktrees)
    evaluations = [result for run in runs if (result := eval_result(run)) is not None]
    view = catch_up(runs, evaluations, [s.experiment for s in sourced], since=since, now=now)
    return {
        "generated_at": now.isoformat(timespec="seconds"),
        "graph": _plain(dataclasses.asdict(dashboard_data(runs, _infos(sourced)))),
        "catch_up": _plain(dataclasses.asdict(view)),
        "experiments": [_experiment_json(s) for s in sourced],
    }


def _finite(value: Any) -> Any:
    """``value`` with NaN and infinities as ``None``, which JSON can carry: a diverged loss stays drawable."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {key: _finite(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_finite(item) for item in value]
    return value


class UnknownRunError(LookupError):
    pass


def metrics_json(sources: Sources, label: str) -> dict[str, Any]:
    """The points ``label`` tracked.

    Raises:
        UnknownRunError: No store holds the run.
    """
    for run in _runs(sources):
        if run.label == label:
            return {"run": label, "points": _plain([dataclasses.asdict(p) for p in read_metrics(run.path)])}
    raise UnknownRunError(label)


def host_name(header: str) -> str:
    """The name in a ``Host`` header, without its port, lowercased."""
    return header.rpartition(":")[0].lower() if ":" in header else header.lower()


def make_server(sources: Sources, port: int, allowed_hosts: frozenset[str]) -> ThreadingHTTPServer:
    """A server for ``sources`` on ``127.0.0.1:port``; ``port`` 0 picks a free one.

    ``allowed_hosts`` are the names besides ``127.0.0.1`` and ``localhost`` a request may name.
    """
    allowed = LOCAL_NAMES | {name.lower() for name in allowed_hosts}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            named = [self.headers.get("Host", ""), *self.headers.get_all("X-Forwarded-Host", [])]
            if any(host_name(header) not in allowed for header in named):
                self.send_error(HTTPStatus.FORBIDDEN, "this host name is not served; see serve --allowed-host")
                return
            try:
                self._route()
            except Exception as e:  # one unreadable file or doc: say so instead of dropping the connection
                logger.exception("dashboard request %s failed", self.path)
                self._send(HTTPStatus.INTERNAL_SERVER_ERROR, "text/plain; charset=utf-8", f"{e}".encode())

        def _route(self) -> None:
            url = urlparse(self.path)
            query = {key: values[-1] for key, values in parse_qs(url.query).items()}
            now = current_time()
            if url.path == "/":
                self._send(HTTPStatus.OK, "text/html; charset=utf-8", PAGE.encode())
            elif url.path == "/api/state":
                since = recorded_time(query["since"]) if "since" in query else now - DEFAULT_WINDOW
                state = state_json(sources, since=since, now=now, include_worktrees=query.get("worktrees") == "1")
                self._send_json(state)
            elif url.path == "/api/metrics" and "run" in query:
                try:
                    self._send_json(metrics_json(sources, query["run"]))
                except UnknownRunError:
                    self._send(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"no such run")
            else:
                self.send_error(HTTPStatus.NOT_FOUND)

        def _refuse(self) -> None:
            self.send_error(HTTPStatus.METHOD_NOT_ALLOWED, "the dashboard is read-only")

        do_POST = do_PUT = do_PATCH = do_DELETE = _refuse

        def _send_json(self, value: object) -> None:
            self._send(HTTPStatus.OK, "application/json", json.dumps(_finite(value), allow_nan=False).encode())

        def _send(self, status: HTTPStatus, content_type: str, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 (the stdlib signature)
            logger.debug(format, *args)

    return ThreadingHTTPServer((HOST, port), Handler)
