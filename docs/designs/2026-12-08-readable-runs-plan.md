---
date: 2026-12-08
summary: Implementation plan for readable run names, the shared worktree store, and the graph dashboard
---

# Readable runs, worktrees, and a dashboard: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or
> superpowers:executing-plans to implement this plan task by task. Steps use checkbox (`- [ ]`)
> syntax for tracking.

**Goal:** People read runs, artifacts, and evaluations by plain names; runs work from any worktree
into one store; a static HTML page draws every output as a directed graph.

**Architecture:** Dev versions become `[label-]YYYY-MM-DD[-N]-dev`, claimed atomically under
`{prefix}/.claims/`. Hashes leave every printed line but stay in records. Git helpers move to
`repro/git.py` so `settings.prefix()` can find the main checkout. `repro/dashboard.py` turns run
records into nodes, edges, and an ordered layout in Python, and writes one self-contained page whose
inline JS adds selection, zoom, and an optional force layout.

**Tech stack:** Python 3.13, click, pydantic, PyYAML; vanilla HTML, CSS, and JS (no library).

**Spec:** `docs/designs/2026-12-08-readable-runs-design.md`

## Global constraints

- AGENTS.md: no backward-compatibility shims; update every call site and test; all imports at the top
  of a file; `StrEnum` over string keys; dataclasses over dicts; no `_s` suffixes.
- No commits: the owner commits. The working tree holds another session's uncommitted tach/docs work;
  leave it alone.
- `repro` imports nothing from `project` or `experiments` (`tests/test_boundaries.py`).
- Dev version format: `[<label>-]YYYY-MM-DD[-N]-dev`, the first of a day without a count, later ones
  counting from 2; one version per launch; count per user and label across everything launched.
- Override value slug: characters outside `[A-Za-z0-9_.+-]` become one `-`, stripped, cut to 40;
  joined suffix capped at 100 characters, ending `,+N-more`.
- Dashboard at `{prefix}/dashboard.html`; colors from Calm Systems tokens (`primary` #3e5a7e /
  #a3b8d6, neutral surfaces and ink); no red or green; Instrument Sans and Inter with system
  fallbacks (no network request: font stacks only, no Google Fonts link).
- Checks that must pass at the end: `uv run python -m repro.docs`, `uv run pytest`,
  `uv run ruff check --fix . && uv run ruff format .`, `uvx ty@0.0.84 check --error-on-warning`.

## Review focus

1. Two launches racing for the same day's count: each gets a distinct version (test in Task 3).
2. Old token-format outputs (`20261208-061927-937b-dev`) under the prefix: `runs list`, references,
   and the dashboard keep working and never mistake them for the new format (Tasks 3, 7).
3. A label that itself looks like a date or ends in digits (`--version 2026-12-08-dev` passed as a
   label, `probe2-dev`): parsing stays unambiguous (Task 3).
4. A recorded string holding HTML or `</script>` (a note, a config value) cannot break the page
   (Task 7).
5. An output with no record or no provenance (started, failed, manual write): it appears in the
   `unknown code` group, not a crash (Task 7).

---

### Task 1: Git helpers and the shared prefix

**Files:**
- Create: `repro/git.py`
- Modify: `repro/provenance.py` (remove `read_git`, `run_git`; import them), `repro/settings.py`,
  `repro/experiment/cli.py`, `repro/experiment/runs.py`, `tests/test_settings.py`, any test importing
  `read_git`/`run_git` from provenance
- Test: `tests/test_settings.py`, `tests/conftest.py` (a `git_repo` fixture if none exists)

**Interfaces:**
- Produces: `repro.git.read_git(args, repo_dir=None) -> str`, `repro.git.run_git(args, repo_dir=None,
  env=None) -> str` (moved unchanged); `repro.git.main_checkout(cwd: Path) -> Path | None` (parent of
  `--path-format=absolute --git-common-dir`, `None` outside Git); `settings.prefix() -> str`.

- [ ] **Step 1: Write failing tests** in `tests/test_settings.py`:
  `test_prefix_in_a_linked_worktree_is_the_main_checkouts_artifacts` (make a repo with one commit,
  `git worktree add ../wt`, `monkeypatch.chdir(wt)`, unset `REPRO_PREFIX`; assert
  `settings.prefix() == str(main / "artifacts")`), `test_prefix_outside_git_is_cwd_artifacts`, and
  `test_repro_prefix_wins_over_the_checkout`.
- [ ] **Step 2: Run** `uv run pytest tests/test_settings.py -v`; the worktree test fails.
- [ ] **Step 3: Implement** `repro/git.py` and `settings.prefix()`: `$REPRO_PREFIX`, else
  `main_checkout(Path.cwd()) / DEFAULT_PREFIX`, else `./artifacts`, always absolute.
  `main_checkout` is `functools.cache`d on its `cwd` argument. Update every `read_git`/`run_git`
  import.
- [ ] **Step 4: Run** `uv run pytest -q`; all pass.

### Task 2: Provenance records the worktree

**Files:**
- Modify: `repro/provenance.py`, `repro/experiment/runs.py` (`describe`)
- Test: `tests/test_provenance.py`, `tests/experiment/test_runs.py`

**Interfaces:**
- Consumes: `repro.git.read_git`.
- Produces: `Provenance.worktree: str | None = None` (absolute top-level path of a linked worktree,
  `None` in the main checkout); `Provenance.label` adds `(worktree <folder name>)` after the
  commit; `runs show` prints `  Worktree     <path>` after `Commit` when set.

- [ ] **Step 1: Write failing tests:** `test_capture_in_a_worktree_records_its_branch_commit_and_path`
  (worktree on branch `feature-x` with its own commit: `branch == "feature-x"`, `base_commit` is that
  commit's short hash, `worktree == str(wt)`), `test_capture_in_the_main_checkout_records_no_worktree`,
  `test_label_names_the_worktree_folder` (`"(worktree wt)" in label`),
  `test_snapshot_saved_in_a_worktree_is_visible_from_the_main_checkout` (dirty file in `wt`,
  `save_snapshot` there, `snapshot_commits(main)` contains it and `git show <commit>:file` from
  `main` has the dirty content), and in `test_runs.py`
  `test_show_prints_the_worktree_line`.
- [ ] **Step 2: Run** them; they fail on the missing field.
- [ ] **Step 3: Implement** in `Provenance.capture`: one `rev-parse --path-format=absolute --git-dir
  --git-common-dir --show-toplevel` call; `worktree = toplevel if git_dir != common_dir else None`.
- [ ] **Step 4: Run** `uv run pytest tests/test_provenance.py tests/experiment/test_runs.py -v`; pass.

### Task 3: Dated dev versions, claims, and references

**Files:**
- Create: `repro/experiment/dev_versions.py`
- Modify: `repro/experiment/run_refs.py`, `repro/experiment/cli.py`, `repro/experiment/runs.py`
  (help text), `tests/experiment/test_run_refs.py`, `tests/experiment/test_cli.py`,
  `tests/test_toy_end_to_end.py`
- Test: `tests/experiment/test_dev_versions.py`

**Interfaces:**
- Produces in `run_refs.py`: `DevVersion(label: str | None, date: datetime.date, count: int)` frozen
  dataclass with `parse(version: str) -> DevVersion | None` (classmethod; regex
  `^(?:(?P<label>.+?)-)?(?P<date>\d{4}-\d{2}-\d{2})(?:-(?P<count>\d+))?-dev$`, count defaults to 1,
  an invalid date returns `None`), `__str__` (the inverse), and `short -> str` (without `-dev`).
  `SCRATCH_DIRS` gains `.claims`. `TOKEN`, `StampedVersion`, `stamped` are deleted.
- Produces in `dev_versions.py`: `CLAIMS_DIR = ".claims"`;
  `next_dev_version(prefix: str, user: str, label: str | None, today: date) -> str` (first free,
  not claimed); `claim_dev_version(prefix, user, label, today) -> str` (loops `os.mkdir` of
  `{prefix}/.claims/<user>/<version>` from the first free candidate, moving on on
  `FileExistsError`). A candidate is taken when an output under `users/<user>/` carries it or its
  claim exists.
- Consumed by `cli.py`: replaces `run_version`/`secrets.token_hex`; `--resume` accepts a full
  version or its short form.

- [ ] **Step 1: Write failing tests** in `test_dev_versions.py`:
  `test_first_run_of_a_day_has_no_count` (`"2026-12-08-dev"`),
  `test_second_claim_takes_count_two`, `test_label_prefixes_the_date` (`"probe-2026-12-08-dev"`),
  `test_an_existing_output_without_a_claim_is_skipped`,
  `test_concurrent_claims_get_distinct_versions` (8 threads behind a `threading.Barrier`, all
  distinct), `test_next_dev_version_does_not_claim`, `test_parse_round_trips`,
  `test_old_token_version_does_not_parse` (`DevVersion.parse("20261208-061927-937b-dev") is None`),
  `test_label_that_ends_in_digits_parses` (`probe2-2026-12-08-3-dev` → label `probe2`, count 3).
  In `test_run_refs.py`, replace the token tests with `test_short_form_names_the_dev_version`,
  `test_latest_orders_by_date_then_count`, `test_label_names_newest_of_that_label`.
  In `test_cli.py`: `test_plan_prints_the_next_free_version_without_claiming` (no `.claims` dir
  after a plan) and `test_run_claims_and_prints_the_resume_short_form`
  (`"--resume 2026-12-08"` in output; fake today by monkeypatching the module's `today` hook,
  e.g. a `_today()` function in `cli.py`).
- [ ] **Step 2: Run** `uv run pytest tests/experiment -v`; the new tests fail.
- [ ] **Step 3: Implement** the interfaces above. In the `cli.py` wrapper, a mutable `--version`
  resolves to `claim_dev_version` when `do_run`, else `next_dev_version`; the launch line reads
  `Run version: <v> (the next free one; --run claims it)` for a plan and `Run version: <v> (continue
  it with --resume <short>)` for a run. `resume_version(prefix, value)` maps a short form to the
  matching dev version of the current user; `resolve_run` matches full, short, `latest`, then label.
  Update `run_refs` and `cli` docstrings and help texts.
- [ ] **Step 4: Update** `tests/test_toy_end_to_end.py` to resume and show by short form, then run
  `uv run pytest -q`; all pass.

### Task 4: Readable override names

**Files:**
- Modify: `repro/experiment/overrides.py`, `repro/execution/cache_state.py:100-110`
- Test: `tests/experiment/test_overrides.py`, `tests/execution/test_cache_state.py`

**Interfaces:**
- Produces: `Overrides.named(name) -> str` with no digest; `Overrides.digest` and `Overrides.run_id`
  deleted. The in-graph collision raises `FingerprintMismatchError` whose message lists changed
  values via `describe_drift` and says: change one value's spelling, or launch them separately.

- [ ] **Step 1: Write failing tests:** `test_structured_value_is_named_by_its_slug`
  (`optimizer={type: muon}` → `name/optimizer=type-muon`), `test_long_value_is_cut_to_40`,
  `test_many_overrides_end_with_n_more` (suffix ≤ 100 chars, ends `,+2-more` for the right N),
  `test_name_never_contains_a_digest` (no 8-hex run in any name), and in `test_cache_state.py`
  `test_two_recipes_under_one_name_list_the_changed_values` (message contains the changed field and
  no fingerprint). Delete `test_each_trial_gets_its_own_run_id`.
- [ ] **Step 2: Run** them; they fail.
- [ ] **Step 3: Implement.** Delete `_PLAIN_VALUE` if unused.
- [ ] **Step 4: Run** `uv run pytest -q`; pass.

### Task 5: No fingerprints in printed output

**Files:**
- Modify: `repro/experiment/cli.py:_print_plan`, `repro/execution/step_runner.py:246`,
  `repro/execution/artifact.py:drift_message`, `repro/execution/lazy.py:_refuse_drift`
- Test: `tests/experiment/test_cli.py`, `tests/execution/test_lazy.py`, `tests/execution/test_step_runner.py`

**Interfaces:**
- Produces: `drift_message(name: str, version: str, change: str) -> str` (fingerprint parameters
  removed): `"{name}@{version} was built from another recipe.{change}\n"` plus the two ways forward;
  when `change` is empty it says the recorded recipe's config was not kept, so the change cannot be
  listed. Plan line: `f"  {state:<26} {label}"`. Log: `"Building %s at %s"`.

- [ ] **Step 1: Write failing tests:** `test_plan_shows_no_fingerprint` (no recorded or current
  fingerprint string appears in the plan), `test_drift_message_names_changed_values_not_hashes`,
  `test_runner_log_names_the_label_without_a_fingerprint` (caplog).
- [ ] **Step 2: Run** them; they fail.
- [ ] **Step 3: Implement** and update existing assertions that matched the old text.
- [ ] **Step 4: Run** `uv run pytest -q`; pass.

### Task 6: Toy names and docs

**Files:**
- Modify: `experiments/toy_regression.py` (`DATA_NAME = "toy-regression/data"`,
  `TRAIN_NAME = "toy-regression/train"`), `tests/test_toy.py`, `tests/test_toy_end_to_end.py`, every
  test naming `toy/`, `README.md`, `repro/README.md`, module docstrings showing token versions or
  `set-<digest>`.

- [ ] **Step 1: Replace** names and examples; `grep -rn "toy/\|[0-9a-f]\{4\}-dev\|set-" README.md
  repro experiments tests` finds none of the old forms (other than unrelated matches).
- [ ] **Step 2: Run** `uv run pytest -q`; pass.

### Task 7: Dashboard data, layout, and page

**Files:**
- Create: `repro/dashboard.py`, `repro/dashboard.html.template` only if the page outgrows a module
  constant (prefer a constant)
- Modify: `repro/experiment/cli.py` (refresh after `--run`)
- Test: `tests/test_dashboard.py`

**Interfaces:**
- Consumes: `run_refs.collect_runs`, `Run`, `RunState`; `repro.docs.read_docs`, `Kind`, `Doc`;
  `evaluation.contract.EvalResult`, `artifact.result_type_name`; `Provenance.worktree`.
- Produces:
  - `NodeKind(StrEnum)`: `DATA`, `RUN`, `EVALUATION` (evaluation by `result_type`; else data when the
    record has no deps; else run).
  - `CodeSource(StrEnum)`: `MAIN_CHECKOUT`, `WORKTREE`, `UNCOMMITTED`, `UNKNOWN` (uncommitted wins
    over worktree; no provenance is unknown).
  - `Node(id: str, label: str, short: str, kind: NodeKind, state: RunState, group: str,
    source: CodeSource, experiment: str | None, x: float, y: float, panel_html: str)`;
    `Edge(source: str, target: str)`; `Group(key: str, branch: str, place: str, top: float)`
    (`place` is `"main checkout"`, `"worktree ../<folder>"`, or `"unknown code"`).
  - `ExperimentInfo(slug: str, summary: str, status: str | None)`.
  - `dashboard_data(runs: list[Run], experiments: list[ExperimentInfo]) -> DashboardData` (pure,
    includes layout), `render_dashboard(data: DashboardData, generated_at: datetime) -> str` (pure),
    `write_dashboard(prefix: str, docs_dir: Path | None) -> Path`, click `main(prefix)`.
  - `.label` is `name@version`; `.short` drops `users/<you>/`; an evaluation's short label adds
    suite, step, and its first metric.

Layout (`ordered_layout`, the algorithm the tests do not pin):

```
depth(n) = 0 if no input is on the page, else 1 + max(depth(input))
groups ordered: main checkout first, then worktrees by folder, then unknown code; within, by branch
band height = rows of its fullest column * ROW; bands stacked with GAP
within a band column, order by mean y of inputs already placed, then by label
x = LEFT + depth * COLUMN
```

- [ ] **Step 1: Write failing tests** in `tests/test_dashboard.py` with records written by
  `write_record` and status files under a `tmp_path` prefix:
  `test_inputs_become_edges_into_the_outputs_that_used_them`,
  `test_kinds_are_data_run_and_evaluation`,
  `test_main_checkout_worktree_and_uncommitted_are_distinct_sources`,
  `test_groups_put_the_main_checkout_first`,
  `test_columns_follow_depth` (data x < run x < evaluation x),
  `test_nodes_within_a_column_follow_their_inputs` (two runs fed by two data nodes in reverse name
  order keep edges uncrossed),
  `test_output_without_provenance_is_in_unknown_code`,
  `test_old_token_versions_are_drawn_like_any_version`,
  `test_recorded_html_is_escaped` (note `</script><b>x` never appears raw in the page),
  `test_run_panel_lists_its_evaluations` (suite, step, metric value in the panel),
  `test_page_makes_no_network_request` (no `http://` or `https://` `src`/`href` in the page),
  `test_empty_prefix_renders_a_page_that_says_no_runs_yet`.
- [ ] **Step 2: Run** `uv run pytest tests/test_dashboard.py -v`; they fail.
- [ ] **Step 3: Implement** the data and layout functions; then `render_dashboard`: one HTML string
  with Calm Systems tokens as CSS variables (`light-dark()` plus `[data-theme]` overrides), a filter
  box, an experiment picker, the graph as inline SVG at the ordered positions (arrowheads; filled
  dot / ring / dashed ring by source; size by kind; band labels at the left; column labels at the
  bottom), the panels below with only the selected one shown, and the data embedded as
  `<script type="application/json">` with `<` escaped as `<`. Inline JS: select on click (the
  newest run selected at load), hover dims non-neighbors, wheel zoom and background-drag pan by
  `viewBox`, the Float checkbox (off by default, remembered in `localStorage`) running repulsion,
  edge springs, and a pull to the ordered position, and returning nodes home when unchecked.
- [ ] **Step 4: Wire the refresh:** in the `cli.py` wrapper, wrap `runner(...)` so
  `write_dashboard(settings.prefix(), docs_dir)` runs in a `finally` after a `--run` and the path
  prints as `Dashboard: <path>`; `docs_dir` is `<toplevel>/docs` when it exists. Add
  `test_run_writes_the_dashboard` and `test_plan_does_not_write_the_dashboard` to `test_cli.py`.
- [ ] **Step 5: Run** `uv run pytest -q`; pass.

### Task 8: Decisions, docs, and the end-to-end check

**Files:**
- Create: `docs/decisions/0002-readable-run-names.md`,
  `docs/decisions/0003-shared-artifact-store-across-worktrees.md`,
  `docs/decisions/0004-static-html-graph-dashboard.md` (Decision, Why, Alternatives, Cost if wrong;
  content from the spec's Approaches tables)
- Modify: `docs/index.md` (generated), `README.md` (dashboard section)

- [ ] **Step 1: Write** the three decisions; run `uv run python -m repro.docs`.
- [ ] **Step 2: Run the checks:** `uv run ruff check --fix . && uv run ruff format .`,
  `uvx ty@0.0.84 check --error-on-warning`, `uv run pytest -q`; all clean.
- [ ] **Step 3: End to end** with `REPRO_PREFIX` in the scratchpad: `uv run python -m
  experiments.toy_regression --version dev --sweep "lr=[0.01, 0.1]" --run`, then
  `uv run python -m repro.evaluation.evaluate toy-regression/train/lr=0.1@latest --suite heldout_mse
  --steps all --version dev --run`. Expected: every printed name is words, dates, and config values
  (no 8-hex fingerprint, no 4-hex token); versions `2026-12-08-dev` then `2026-12-08-2-dev`.
- [ ] **Step 4: Open the dashboard** in a browser; check the ordered graph shows data → two runs →
  evaluations in the `main · main checkout` band, clicking a node shows its panel, and Float moves
  and returns nodes. Repeat one run from a temporary `git worktree` and check it appears in its own
  dashed band.
