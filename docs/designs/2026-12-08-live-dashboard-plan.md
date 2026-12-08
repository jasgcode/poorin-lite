---
date: 2026-12-08
summary: Plan for the live dashboard, metric tracking, the W&B mirror, and the catch-up view
---

# Live dashboard implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development
> (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** A read-only local server, shared with `tailscale serve`, shows runs live and finished,
opens on a catch-up view (what changed, what worked, what to look at next), draws metric curves
logged with `track`, and links to an optional W&B mirror.

**Architecture:** `repro/tracking.py` writes `metrics.jsonl` per run and mirrors to W&B through
`repro/wandb_mirror.py` when the launch passes `--wandb`. `repro/docs.py` reads an experiment's
baseline, goal and Log predictions. `repro/dashboard/` becomes a package: the graph layout moves
there unchanged, `catch_up.py` computes the catch-up lists as pure functions, and `server.py` serves
the page and JSON over `http.server`.

**Tech Stack:** Python 3.13 stdlib (`http.server`, `contextvars`, `json`), click, pydantic, optional
`wandb`; the page is plain HTML/CSS/JS with inline SVG.

**Spec:** [2026-12-08-live-dashboard-design.md](2026-12-08-live-dashboard-design.md)

## Global Constraints

- `repro/` never imports `project/` or `experiments/`; every `repro` name project code uses is in
  `tach.toml`'s `[[interfaces]]`, added in the same commit as its first use.
- `wandb` is imported only inside `repro/wandb_mirror.py`, and that module is imported only when a
  launch passed `--wandb` (the one guarded optional import AGENTS.md allows).
- `--wandb` is a launch option, never part of a fingerprint.
- The server binds `127.0.0.1` only; default port `8765` (constant `DEFAULT_PORT`). GET only.
- The page requests nothing but its own server: no CDN, no external fonts.
- Page polls `/api/state` every 5 seconds while visible (constant in the page).
- "Same" is within 1% relative (constant `SAME_TOLERANCE = 0.01`); a run is stalled after 30
  minutes without new metrics (`STALL_AFTER = timedelta(minutes=30)`); a first visit shows the last
  24 hours (`FIRST_VISIT_WINDOW`, in the page).
- `metrics.jsonl` lines: `{"step": int, "time": ISO-8601, "metrics": {str: float}}`.
- `goal:` syntax: `SUITE METRIC lower|higher`. `Expected:` first word: `better|worse|same`
  (optional).
- Calm Systems tokens and rules for the page; labels never by color alone; no unread counters.
- No commits unless the owner asks. When asked, titles are `[repro] ...`, imperative, at most 72
  characters, with no attribution trailer.
- After every task: `uv run ruff check --fix . && uv run ruff format .`,
  `uvx ty@0.0.84 check --error-on-warning`, `uv run pytest -q`; after a task that touches `docs/`,
  `uv run python -m repro.docs` first.

## Review Focus

1. **Two steps of one launch tracking at once.** The runner builds steps concurrently on threads.
   Each `track` must write to its own step's file. Test: two concurrent steps that both track
   write to separate files (Task 1).
2. **A `Tracker` used in a child process.** It must pickle and append to the same file. Test: a
   `multiprocessing` child (spawn) appends a line (Task 1).
3. **A half-written `metrics.jsonl` line read while training writes it.** The reader skips a final
   line that doesn't parse, and still raises on a bad line in the middle. Test in Task 5.
4. **An experiment's baseline that doesn't exist or was never evaluated on the goal suite.** The
   page says so in words instead of failing to load. Test in Task 6.
5. **Recorded text in the page.** Run names, notes and doc text are untrusted; the JSON API is
   rendered with `textContent` only, never `innerHTML` of server strings. Test: a page check in
   Task 8 that no server string reaches `innerHTML`.

---

### Task 1: Track metrics from a step

**Files:**
- Create: `repro/tracking.py`
- Modify: `repro/execution/lazy.py` (the step `fn` in `_lower`), `experiments/toy_regression.py`,
  `tach.toml`, `repro/README.md`
- Test: `tests/test_tracking.py`, `tests/test_toy_end_to_end.py`

**Interfaces:**
- Produces:
  - `METRICS_FILENAME = "metrics.jsonl"`
  - `@dataclass(frozen=True) class TrackingLaunch: wandb_project: str | None; resumed: bool`
  - `tracking_launch(launch: TrackingLaunch) -> ContextManager[TrackingLaunch]`: process-wide like
    `provenance.launched_as`; `current_tracking_launch() -> TrackingLaunch` returns
    `TrackingLaunch(None, False)` outside one.
  - `@dataclass(frozen=True) class Tracker: output_path: str; label: str; job_type: str;
    config: JSONValue; provenance: dict[str, JSONValue]; launch: TrackingLaunch`, with
    `track(self, step: int, metrics: Mapping[str, float]) -> None`.
  - `running_step(tracker: Tracker) -> ContextManager[Tracker]` sets the context variable;
    `current_tracker() -> Tracker` raises `RuntimeError("track() is called outside a repro step")`.
  - `track(step, metrics)` is `current_tracker().track(step, metrics)`.
  - `start_metrics(tracker: Tracker) -> None`: deletes `metrics.jsonl` unless `launch.resumed`.
- Consumes: `canonical_json`, `launch_provenance()` from `repro`.

- [ ] **Step 1: Write the failing tests** in `tests/test_tracking.py`:
  - `test_track_appends_one_line_per_call` asserts two calls give two lines with `step`, `time`, `metrics`.
  - `test_track_outside_a_step_raises` asserts `RuntimeError` with "outside a repro step".
  - `test_concurrent_steps_write_their_own_files` uses a `ThreadPoolExecutor` that runs two
    `contextvars.copy_context().run` calls, each inside `running_step`. It asserts each file has
    only its own lines.
  - `test_a_tracker_pickles_and_tracks_from_a_child_process` uses a `spawn` context `Process`. The
    child calls `tracker.track(3, {...})`, and the file then has the line.
  - `test_a_fresh_launch_starts_a_fresh_file` asserts `start_metrics` removes old lines when `resumed=False`.
  - `test_a_resume_replaces_points_from_the_first_tracked_step_on`: the file has steps 50/100/150,
    and the resumed tracker's first call is step 100. Afterwards the steps read 50, then the new 100.
  - `test_a_built_step_can_track` builds a tiny `ArtifactStep` whose `run` calls `track`, using
    `lazy.run`, and asserts `metrics.jsonl` exists in its output.
- [ ] **Step 2: Run** `uv run pytest tests/test_tracking.py -q`. Expected: FAIL with
  `ModuleNotFoundError: repro.tracking`.
- [ ] **Step 3: Implement `repro/tracking.py`.** Then, in `lazy._lower`'s `fn`, build the
  `Tracker` from the handle once `config` exists:
  - `job_type` is `result_type_name(artifact_type)`;
  - `config` is `json.loads(canonical_json(config))`;
  - `provenance` is `launch_provenance().model_dump(mode="json")`, or the dataclass equivalent the
    type uses.

  Call `start_metrics` (skipped for a pin), then run `_handle.run(config)` inside `running_step`.
  Track the resume trim per process in a module-level `set[str]` of output paths, guarded by a lock.
- [ ] **Step 4: Run** `uv run pytest tests/test_tracking.py -q`. Expected: PASS.
- [ ] **Step 5: Switch the toy to `track`.** Replace the `logger.info("step %d train/mse ...")`
  call in `train` with `track(step, {"train/mse": mse(params, points)})`. Add
  `"tracking\\.(track|current_tracker|Tracker)"` to `tach.toml`. Extend
  `test_toy_end_to_end.py`: after the run, the train output's `metrics.jsonl` has steps 50, 100,
  150 and 200. Add a `tracking.py` row and a short "Tracking metrics" section to `repro/README.md`,
  including the DDP pattern (`if rank == 0: tracker.track(...)`).
- [ ] **Step 6: Run** the full checks (Global Constraints). Expected: all pass.

### Task 2: Mirror tracked metrics to W&B

**Files:**
- Create: `repro/wandb_mirror.py`
- Modify: `repro/tracking.py`, `repro/experiment/cli.py`, `repro/evaluation/evaluate.py`,
  `pyproject.toml` (`[project.optional-dependencies] wandb = ["wandb>=0.19"]`), `repro/README.md`
- Test: `tests/test_wandb_mirror.py`, `tests/experiment/test_cli.py`

**Interfaces:**
- Consumes: `Tracker`, `TrackingLaunch`, `tracking_launch` (Task 1).
- Produces:
  - `WANDB_FILENAME = "wandb.json"`
  - `WandbLink(BaseModel): project: str; run_id: str; url: str`
  - `wandb_run_id(label: str) -> str`: stable, at most 64 characters of `[a-z0-9]`.
  - `open_run(tracker: Tracker) -> WandbRun`: calls `wandb.init` and writes `wandb.json`.
  - `WandbRun.log(step, metrics)`, `WandbRun.finish(failed: bool)`.
  - `write_eval_summary(run_path: str, result: EvalResult) -> None`.
  - `require_wandb() -> None` raises `click.UsageError` naming `uv sync --extra wandb` when
    `wandb` is not importable.

- [ ] **Step 1: Write the failing tests.** They use a fake `wandb` module installed with
  `monkeypatch.setitem(sys.modules, "wandb", fake)`: a tiny object that records `init` kwargs,
  `log` calls, `summary` updates and `finish(exit_code=)`.
  - `test_first_track_opens_one_wandb_run_named_after_the_artifact` asserts:
    - `init` was called once;
    - `name == label`, `group ==` the version, `job_type`;
    - `config["provenance"]["branch"]`;
    - `tags` holding the experiment slug, branch and worktree name;
    - `id == wandb_run_id(label)`, `resume == "allow"`;
    - `wandb.json` holds the URL.
  - `test_a_step_that_never_tracks_opens_no_wandb_run`.
  - `test_a_failed_step_finishes_its_wandb_run_as_failed` (`exit_code=1`).
  - `test_without_wandb_the_mirror_is_never_imported`: a launch without `--wandb`, then
    `"repro.wandb_mirror" not in sys.modules` (run in a subprocess so earlier imports don't leak).
  - `test_an_evaluation_writes_its_scores_into_the_run_summary`: summary key
    `heldout_mse/step-200/eval/mse`.
  - `test_an_evaluated_run_without_wandb_json_logs_and_goes_on` (`caplog`).
  - In `test_cli.py`: `test_wandb_without_the_package_is_refused_before_building`. It installs a
    `sys.modules["wandb"] = None` shim and asserts the exit message names `uv sync --extra wandb`
    and that no output directory was created.
- [ ] **Step 2: Run** `uv run pytest tests/test_wandb_mirror.py -q`. Expected: FAIL with
  `ModuleNotFoundError: repro.wandb_mirror`.
- [ ] **Step 3: Implement.**
  - `Tracker.track` opens the W&B run on its first call when `launch.wandb_project` is set. The
    open run is kept per output path in a process-level dict.
  - The step `fn` finishes the open run after `run` returns or raises.
  - `cli.py` adds `--wandb PROJECT` to `build_options_with_runner`. It calls `require_wandb()`
    before any build and wraps `runner(...)` in
    `tracking_launch(TrackingLaunch(wandb, resume_version is not None))`.
  - `run_evaluation` calls `write_eval_summary(config.run, result)` when the launch has a W&B project.
- [ ] **Step 4: Run** the tests. Expected: PASS.
- [ ] **Step 5:** Add `wandb` to `pyproject.toml` as an extra. Run `uv lock` and check that the
  `uv.lock` diff adds only `wandb` and its dependencies. Document `--wandb` in `repro/README.md`.
- [ ] **Step 6: Run** the full checks. Expected: all pass.

### Task 3: Record the machine that built each artifact

**Files:**
- Modify: `repro/provenance.py`, `repro/experiment/runs.py` (`show` prints a "Host" line)
- Test: `tests/test_provenance.py`, `tests/experiment/test_runs.py`

**Interfaces:**
- Produces: `Provenance.host: str | None = None`, set by `capture()` to `socket.gethostname()`.

- [ ] **Step 1:** `test_capture_records_the_host` asserts `Provenance.capture().host ==
  socket.gethostname()`. `test_show_prints_the_host` covers the "Host" line.
- [ ] **Step 2:** Run them. Expected: FAIL (no field).
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the full checks. Expected: all pass. The CrossHair property run is not
  needed: the fingerprint is untouched.

### Task 4: Experiments name a baseline, a goal and their predictions

**Files:**
- Modify: `repro/docs.py`, `docs/README.md` (template and rules)
- Test: `tests/test_docs.py`

**Interfaces:**
- Produces:
  - `class Direction(StrEnum): LOWER = "lower"; HIGHER = "higher"`
  - `@dataclass(frozen=True) class Goal: suite: str; metric: str; direction: Direction`
  - `class Prediction(StrEnum): BETTER = "better"; WORSE = "worse"; SAME = "same"`
  - `@dataclass(frozen=True) class LogEntry: date: datetime.date; expected: Prediction | None;
    expected_text: str`
  - `@dataclass(frozen=True) class Experiment: slug: str; summary: str; status: str;
    baseline: str | None; goal: Goal | None; log: tuple[LogEntry, ...]; path: Path`
  - `read_experiment(path: Path) -> Experiment` and `read_experiments(docs_dir: Path) ->
    list[Experiment]`.
  - The experiment kind allows the optional header fields `baseline` and `goal`. Other kinds still
    reject them as unknown.

- [ ] **Step 1: Write the failing tests:**
  - `test_an_experiment_may_name_a_baseline_and_a_goal` parses `goal: heldout_mse eval/mse lower`
    to `Goal("heldout_mse", "eval/mse", Direction.LOWER)`.
  - `test_a_goal_that_does_not_read_suite_metric_direction_is_refused`: `DocError` mentions
    "goal", for `goal: eval/mse down`.
  - `test_a_baseline_that_is_not_name_at_version_is_refused`.
  - `test_a_decision_with_a_goal_field_is_refused` ("unknown field 'goal'").
  - `test_log_entries_carry_their_prediction`: three `### YYYY-MM-DD` entries with
    `Expected: better. …`, `Expected: Muon wins` and none. They give `BETTER`, `None` with text,
    and `None` with empty text.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. The prediction is the first word of the `Expected:` line, lowercased
  and stripped of punctuation, when it is one of the three.
- [ ] **Step 4:** Update `docs/README.md`: the template gains `baseline:` and `goal:`, and the
  `Expected:` example starts with `better.`. The rules say both fields are optional and that
  the word is optional but needed for a surprise check. Run `uv run python -m repro.docs`, then the
  full checks. Expected: all pass.

### Task 5: Turn the dashboard into a package and read metrics

**Files:**
- Move: `repro/dashboard.py` → `repro/dashboard/graph.py` (layout, nodes, panels: unchanged
  behavior). The page template moves to `repro/dashboard/page.py`.
- Create: `repro/dashboard/__init__.py` (empty), `repro/dashboard/metrics.py`
- Move: `tests/test_dashboard.py` → `tests/dashboard/test_graph.py` (+ `tests/dashboard/__init__.py`)
- Test: `tests/dashboard/test_metrics.py`

**Interfaces:**
- Produces:
  - `MetricPoint(step: int, time: datetime, metrics: dict[str, float])`
  - `read_metrics(output_path: str) -> list[MetricPoint]`: `[]` when there is no file.
  - `last_metric_time(output_path: str) -> datetime | None`: the file's mtime.
  - `graph.dashboard_data(runs, experiments)` keeps its signature. `ExperimentInfo` is replaced by
    `docs.Experiment`.

- [ ] **Step 1: Move the module and tests.** Fix the imports and run
  `uv run pytest tests/dashboard -q`. Expected: PASS (behavior unchanged).
- [ ] **Step 2: Write the failing tests:**
  - `test_metrics_are_read_in_step_order`.
  - `test_a_half_written_last_line_is_skipped`.
  - `test_a_bad_line_in_the_middle_raises` (`ValueError` naming the file and line number).
  - `test_no_metrics_file_reads_as_no_points`.
- [ ] **Step 3:** Run. Expected: FAIL. Implement. Run the full checks. Expected: all pass.

### Task 6: Compute the catch-up view

**Files:**
- Create: `repro/dashboard/catch_up.py`
- Test: `tests/dashboard/test_catch_up.py`

**Interfaces:**
- Consumes: `Run`, `collect_runs`, `EvalResult`, `Experiment`, `Goal`, `Prediction`,
  `read_metrics`, `last_metric_time`.
- Produces (pure: every input passed in, no clock or disk reads beyond `read_metrics`):
  - `class Verdict(StrEnum): BETTER, WORSE, SAME, NOT_EVALUATED, NO_BASELINE`
  - `@dataclass(frozen=True) class Score: step: int; value: float`
  - `@dataclass(frozen=True) class RunChange: label: str; experiment: str | None;
    state: RunState; changed_config: tuple[str, ...]; code_changed: bool | None`
  - `@dataclass(frozen=True) class Outcome: label: str; experiment: str; run_score: Score | None;
    baseline_score: Score | None; verdict: Verdict; expected: Prediction | None; surprised: bool`
  - `class LookReason(StrEnum): FAILED, STALLED, NOT_EVALUATED, SURPRISED, LOG_BEHIND`
  - `@dataclass(frozen=True) class LookAt: label: str; reason: LookReason; text: str`
  - `@dataclass(frozen=True) class CatchUp: since: datetime; changed: tuple[RunChange, ...];
    outcomes: tuple[Outcome, ...]; look_at: tuple[LookAt, ...]`
  - `catch_up(runs: Sequence[Run], evaluations: Sequence[EvalResult], experiments:
    Sequence[Experiment], *, since: datetime, now: datetime) -> CatchUp`
  - `verdict(run: Score | None, baseline: Score | None, goal: Goal) -> Verdict`, using
    `SAME_TOLERANCE`.
  - `config_changes(run_config: JSONValue, baseline_config: JSONValue) -> tuple[str, ...]`:
    dotted paths, e.g. `("lr",)`.

- [ ] **Step 1: Write the failing tests.** Build runs with the `_output` helper from
  `tests/dashboard/test_graph.py`, moved to `tests/dashboard/fixtures.py`.
  - `test_only_runs_since_the_last_look_are_listed_as_changed`.
  - `test_a_change_names_the_config_values_that_differ_from_the_baseline` → `("lr",)`.
  - `test_code_changed_compares_snapshot_or_base_commits`.
  - `test_a_lower_goal_makes_a_lower_score_better`.
  - `test_within_one_percent_is_same`.
  - `test_scores_compare_at_the_highest_step_both_evaluated`: the run is at 100 and 200, the
    baseline only at 100, so the comparison is at 100.
  - `test_a_run_without_a_goal_suite_evaluation_is_not_evaluated_yet`.
  - `test_a_missing_baseline_reads_no_baseline_not_an_error` (Review Focus 4).
  - `test_a_run_belongs_to_the_latest_log_entry_on_or_before_its_day`.
  - `test_a_verdict_unlike_the_prediction_is_a_surprise_and_listed_to_look_at`.
  - `test_no_prediction_means_no_surprise_check`.
  - `test_look_at_lists_failed_stalled_unevaluated_and_log_behind`. A started run whose metrics
    file mtime is 31 minutes before `now` is stalled; one at 29 minutes is not.
- [ ] **Step 2:** Run. Expected: FAIL. Implement. Run the full checks. Expected: all pass.

### Task 7: Serve it

**Files:**
- Create: `repro/dashboard/server.py`, `repro/dashboard/__main__.py`
- Modify: `repro/experiment/cli.py` (delete `_refresh_dashboard`, its call and its tests),
  `repro/git.py` (`worktree_tops(cwd: Path) -> list[Path]` from
  `git worktree list --porcelain`)
- Delete: `write_dashboard`, `DASHBOARD_FILENAME`, `checkout_docs_dir`'s static-file use
- Test: `tests/dashboard/test_server.py`, `tests/test_git.py` (or extend an existing git test)

**Interfaces:**
- Consumes: `dashboard_data`, `catch_up`, `read_metrics`, `read_experiments`, `collect_runs`.
- Produces:
  - `DEFAULT_PORT = 8765`
  - `@dataclass(frozen=True) class Sources: prefixes: tuple[str, ...]; main_docs: Path | None;
    worktree_docs: tuple[Path, ...]`
  - `state_json(sources: Sources, *, since: datetime, now: datetime, include_worktrees: bool) -> dict`
    has the keys `generated_at`, `graph`, `catch_up` and `experiments`. Each experiment carries
    `source` (`"main checkout"` or `"worktree ../name"`).
  - `metrics_json(sources: Sources, label: str) -> dict`
  - `make_server(sources: Sources, port: int) -> ThreadingHTTPServer` bound to `127.0.0.1`.
  - The click group has `serve --prefix (multiple) --port` and `install-service` (Task 9).
- Routes: `GET /`, `GET /api/state?since=ISO&worktrees=0|1`, `GET /api/metrics?run=LABEL`.
  Anything else is 404, and a non-GET method is 405.

- [ ] **Step 1: Write the failing tests.** They use a real server on port 0 in a thread and
  `urllib.request`, and stop it with `server.shutdown()` in a fixture.
  - `test_state_lists_runs_from_every_prefix_and_groups_by_host`.
  - `test_metrics_returns_a_runs_points`.
  - `test_an_unknown_run_is_404`.
  - `test_the_server_refuses_post` (405).
  - `test_the_server_binds_localhost_only` (`server.server_address[0] == "127.0.0.1"`).
  - `test_worktree_docs_are_read_only_when_asked`: an experiment that exists only in a worktree
    is absent with `worktrees=0` and present with `worktrees=1`, its source naming the worktree.
  - `test_the_copy_with_the_newest_log_entry_wins`.
  - `test_state_reads_new_runs_without_a_restart`: write a run after the first request; the
    second request lists it.
  - `test_a_launch_no_longer_writes_a_static_dashboard` (in `test_cli.py`): no `dashboard.html`
    under the prefix after a `--run`.
- [ ] **Step 2:** Run. Expected: FAIL. Implement. The graph's `Group` key gains the host when
  several hosts are present.
- [ ] **Step 3:** Run the full checks. Expected: all pass.

### Task 8: The live page

**Files:**
- Modify: `repro/dashboard/page.py`
- Test: `tests/dashboard/test_page.py`; a manual check in headless Chrome

**Interfaces:**
- Consumes: the JSON shapes from Task 7.
- Produces: `PAGE: str`, one HTML document served at `/`.

The page, in Calm Systems tokens:
- **Catch-up first:**
  - "Since you last looked (time)", "What changed", "What worked", "Look at next".
  - An "I'm caught up" button stores `now` in `localStorage`.
  - A first visit uses the last 24 hours.
- **The graph** is one button below, with today's graph, detail panel, filter, experiment picker
  and Float.
- **"Include worktrees"** is a checkbox, remembered in `localStorage`, that adds `worktrees=1`.
- **Charts:**
  - Selecting a run shows one inline-SVG line chart per metric.
  - "Compare" checkboxes in the detail panels overlay the selected runs, one line per run,
    labelled at the line's end.
  - Charts of running runs re-fetch `/api/metrics` on each poll.
- **Updates:**
  - It polls every 5 seconds while `document.visibilityState === "visible"`.
  - On a failed poll it keeps the data and shows "Last updated HH:MM:SS; can't reach the server".
- **Phone width** (< 720px): one column, and the graph pans.

- [ ] **Step 1: Write the failing tests:**
  - `test_the_page_requests_only_its_own_server` (no `http`/`https` URL, no `@import`).
  - `test_the_page_never_puts_server_strings_into_innerHTML`: the JS has no `innerHTML =`
    assignment with a non-literal right-hand side (Review Focus 5).
  - `test_the_page_polls_state_while_visible` (the page references `/api/state` and
    `visibilityState`).
- [ ] **Step 2:** Run. Expected: FAIL. Implement.
- [ ] **Step 3: Manual check.**
  - Run the toy with `--run` in the background, then `uv run python -m repro.dashboard serve
    --prefix <scratch>`.
  - Screenshot `http://127.0.0.1:8765/` with headless Chrome at 1440×900 and at 390×844.
    Expected: the catch-up view lists the toy runs, and the train run's curve grows between two
    screenshots taken during training.
- [ ] **Step 4:** Run the full checks. Expected: all pass.

### Task 9: Keep it running and share it on the tailnet; record the decision

**Files:**
- Modify: `repro/dashboard/__main__.py` (`install-service`), `repro/README.md`, `README.md`
- Create: `docs/decisions/0008-live-dashboard-server.md`
- Modify: `docs/decisions/0005-static-html-graph-dashboard.md` (only `status: superseded`)
- Test: `tests/dashboard/test_service.py`

**Interfaces:**
- Produces: `service_unit(python: str, project_dir: Path, prefixes: Sequence[str], port: int) -> str`
  and `install-service --unit-dir PATH` (default `~/.config/systemd/user`). It writes
  `repro-dashboard.service` and prints the two commands
  `systemctl --user enable --now repro-dashboard` and `tailscale serve --bg 8765`. It runs
  neither.

- [ ] **Step 1: Write the failing tests:**
  - `test_the_unit_runs_serve_with_absolute_prefixes_and_port`.
  - `test_install_service_writes_the_unit_and_prints_both_commands`: `CliRunner` with a `tmp_path`
    unit dir, asserting the output contains `tailscale serve --bg 8765` and not `funnel`.
- [ ] **Step 2:** Run. Expected: FAIL. Implement.
- [ ] **Step 3: Write decision 0008** (Decision, Why, Alternatives, Cost if wrong). The Why, in the
  owner's words: "Going to a local server allows for more features and easier ways to understand the
  different changes made, so that it is more tractable and extensible." Alternatives: the static
  file with polling, and W&B as the only dashboard. Set 0005's `status: superseded`. Document
  `serve`, `install-service`, `tailscale serve --bg 8765`, `tailscale serve reset`, and "never
  `funnel`" in `repro/README.md`. Run `uv run python -m repro.docs`.
- [ ] **Step 4:** Run the full checks. Expected: all pass. Then the spec's "Done means":
  - run the toy with `--wandb` (if logged in), or confirm `wandb` is never imported without it;
  - write a toy experiment doc with a baseline, a goal and `Expected: worse.` to force a surprise,
    and check that the catch-up view shows it;
  - the tailnet check is the owner's, since it needs a second device.
