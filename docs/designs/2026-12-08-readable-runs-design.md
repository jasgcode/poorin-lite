---
date: 2026-12-08
summary: Readable run names, artifact storage shared across worktrees, and a static HTML dashboard
---

# Readable runs, worktrees, and a dashboard

## Intent

A person following this project's runs today reads hashes: every dev run's version ends in a random
token (`users/johnnyas/toy/train/lr=0.01@20261208-061927-937b-dev`), that token is what `--resume`
and `runs show NAME@937b` take, the plan and the runner's log lines print 8-hex fingerprints, and an
override value that is not plain text names its trial `set-<md5>`. The owner finds this hard to
follow. They want:

1. **Plain-English names everywhere a person looks**: artifact names, run references, directories,
   plan and log lines. Fingerprints stay as the internal identity and drift key, recorded in
   `.artifact.json`, but a person never has to read one.
2. **Worktree support**: launching from a `git worktree` works like launching from the main
   checkout, and provenance records the right commit, branch, and worktree.
3. **A dashboard**: one place to browse experiments, runs, artifacts, and evaluation results by
   name, with no infrastructure.

## Goals

- A dev run's version is the date plus a daily count: `2026-12-08-dev`, then `2026-12-08-2-dev`.
- Every name a person types or reads is made of words, dates, and config values.
- Runs launched from any worktree of the repository land in one shared store.
- `python -m repro.dashboard` writes one self-contained HTML file, and every `--run` refreshes it.

## Non-goals

- Changing how identity works: `name@version` stays the address, the fingerprint stays the drift
  check, records keep every field they have.
- Hiding Git commit hashes. They are Git's names for code; they keep appearing beside the branch and
  commit subject, and in the Git commands `runs show` prints.
- A live server, a database, or a tracker integration.
- Migrating existing outputs. No backward compatibility (AGENTS.md): old `…-937b-dev` outputs stay
  on disk; references to them work by full version only.

## Anti-goals

- A readable name that silently points at the wrong output. Two recipes may never share an output
  because their names read alike: the existing recipe checks (same `name@version` from two recipes in
  one graph; drift against a recorded recipe) stay, and now carry the collision case too.
- Two concurrent launches, from one checkout or two worktrees, writing to the same dev output.

## Approaches considered

**Dev run naming** (the owner chose date + count):

| Option | Example | Trade-off |
|---|---|---|
| Date + daily count (chosen) | `2026-12-08-dev`, `2026-12-08-2-dev` | Short, sorts, sayable; needs an atomic claim so two launches never take the same count |
| Date + time of day | `2026-12-08-0619-dev` | No counter; longer, and two launches in one minute still collide |
| Random memorable words | `calm-otter-dev` | Sayable; does not sort, does not say when |

**Artifact storage across worktrees** (my call):

| Option | Trade-off |
|---|---|
| Shared, in the main checkout's `artifacts/` (chosen) | One dashboard and one `runs list` see every run; calendar outputs are built once; dev outputs never collide because versions are claimed atomically |
| Per worktree (today's accidental behavior) | Isolation, but a calendar artifact rebuilds in every worktree, `--resume` and `NAME@REF` cannot see a run started elsewhere, and removing a worktree deletes its results |

**Dashboard** (my call):

| Option | Trade-off |
|---|---|
| Static HTML file with an embedded force graph, regenerated after each run (chosen) | Opens from disk with no process running; an interactive graph with no library; one module, no dependency |
| Static Markdown | Renders in an editor, but configs and evaluation tables per run get unwieldy, and no filtering |
| Small local server (`http.server`) | Always fresh, but someone has to start it and keep it running, and it is a second process to test |

## Design

### 1. Dev versions: date and daily count

`repro/experiment/cli.py:run_version` is replaced by a function that **claims** a version:

- Format: `[<label>-]YYYY-MM-DD[-N]-dev`. The first run of a day for a label has no count;
  later ones count from 2. `--version dev` → `2026-12-08-dev`; `--version probe-dev` →
  `probe-2026-12-08-dev`.
- **One launch, one version.** Every artifact a launch builds (its data, every sweep trial) shares
  the launch's version, as today; that is what lets `--resume` take a version with no name. So the
  count is per user and label across everything that user launches that day: a training launch takes
  `2026-12-08-dev`, and an evaluation launched next with `--version dev` takes `2026-12-08-2-dev`.
  (Dev outputs live under `users/<you>/`, so two users may hold the same version.)
- Candidates are tried in order; a candidate is taken when any existing output of this user carries
  it (`collect_runs`) or when its claim exists. The claim is an `os.mkdir` of
  `{prefix}/.claims/<user>/<version>`, which fails atomically for the loser of a race, who moves on
  to the next count. `collect_runs` skips `.claims`. The claim only reserves the name.
- **Only `--run` claims.** A plan (no `--run`, or `--show-config`) computes the next free version
  without claiming it and prints `Run version: 2026-12-08-2-dev (the next free one; --run claims
  it)`. `--run` claims before it constructs the handle graph and prints `Run version: … (continue it
  with --resume 2026-12-08-2)`. A run refused after the claim (code check, drift) leaves a gap in
  the count; that is accepted.
- The date is the local date at launch.
- `run_refs.STAMPED_VERSION` becomes `^(?:(?P<label>.+?)-)?(?P<date>\d{4}-\d{2}-\d{2})(?:-(?P<count>\d+))?-dev$`;
  "newest" orders by `(date, count)`, a missing count reading as 1.
- `validate_version` is unchanged: anything ending in `-dev` is mutable. A dev version and a calendar
  version stay distinguishable by eye (`2026-12-08-dev` vs `2026.12.08`).

**References** (`NAME@REF`, and `--resume REF` without a name):

| REF | Names |
|---|---|
| a full version (`2026-12-08-2-dev`, `2026.12.08`) | itself |
| the version without `-dev` (`2026-12-08-2`, `probe-2026-12-08`) | that dev version |
| `latest` | the newest dev run of `NAME` |
| a label (`probe`) | the newest `probe-…-dev` run |

The 4-hex token form is removed everywhere (`TOKEN`, `StampedVersion.token`, docs, help text). The
launch line reads `Run version: 2026-12-08-2-dev (continue it with --resume 2026-12-08-2)`.

### 2. Readable names for overrides

`Overrides.named` stops falling back to `set-<digest>`:

- Each value is written as a slug: the normalized text with every run of characters outside
  `[A-Za-z0-9_.+-]` replaced by one `-` and stripped of leading/trailing `-`, cut to 40 characters.
  `optimizer={type: muon}` → `optimizer=type-muon`.
- Items are sorted and joined with `,` as today (`lr=0.01,steps=100`). When the joined suffix exceeds
  100 characters, it keeps whole items up to the limit and ends with `,+N-more`.
- Since a slug can map two values to one name, a collision is caught by the existing recipe checks.
  The message of the in-graph check (`cache_state.py`, "built from two recipes in this graph")
  names the colliding config values (via `describe_drift`) instead of two fingerprints, and says the
  two trials' values read alike in a name: change one value's spelling, or launch them separately
  (each launch gets its own dev version). Colliding trials are refused, not renamed.
- `Overrides.digest` and `Overrides.run_id` are deleted: nothing calls `run_id`, and it is the only
  other user of the digest. (A project that adds a tracker derives its run ID from the readable name.)

`=` stays the key/value separator (`lr=0.01`): it reads as "lr is 0.01", and a `-` separator is
ambiguous for negative values.

### 3. No fingerprints in output

- **Plan** (`cli._print_plan`): `  built        users/johnnyas/toy-regression/train/lr=0.01@2026-12-08-dev`
  (state, then label); the fingerprint column is dropped. A drifted artifact keeps its changed-values
  listing underneath.
- **Runner log** (`step_runner.py:246`): `Building users/johnnyas/…@2026-12-08-dev at <path>`.
- **Drift message** (`artifact.drift_message`): `NAME@VERSION was built from another recipe.` followed
  by the changed config values; when the recorded payload is missing, `(the recorded recipe's config
  was not kept, so the change cannot be listed)`. Same two ways forward as today.
- Fingerprints remain in `.artifact.json` (`fingerprint`, `fingerprint_payload`, `accepted_from`) and
  in the `.artifact.started.json` file, and remain what every check compares.

### 4. Example artifact names

`experiments/toy_regression.py` names its artifacts `toy-regression/data` and `toy-regression/train`,
so a dev sweep produces:

```
artifacts/users/johnnyas/toy-regression/data/2026-12-08-dev/
artifacts/users/johnnyas/toy-regression/train/lr=0.01/2026-12-08-dev/
artifacts/users/johnnyas/toy-regression/train/lr=0.1/2026-12-08-dev/
artifacts/users/johnnyas/eval/toy-regression/train/lr=0.01/2026-12-08-dev/heldout_mse/step-200/2026-12-08-2-dev/
```

The evaluation is a second launch, so it takes the next count.

Every doc and docstring example that shows a token-suffixed version is updated (`README.md`,
`repro/README.md`, module docstrings, `--help` texts).

### 5. Worktrees

- **Shared prefix.** `settings.prefix()` resolves, in order: `$REPRO_PREFIX`; else
  `<main checkout>/artifacts`, where the main checkout is the parent of
  `git rev-parse --path-format=absolute --git-common-dir`; else `./artifacts` outside Git. Always
  absolute. The Git lookup runs once per process and working directory (cached), since the prefix is
  read many times per launch.
- **Provenance.** Git commands already run in the launch's working directory, so `HEAD`, the branch,
  `git stash create`, and the status are the worktree's. `Provenance` gains
  `worktree: str | None`: the linked worktree's top-level path, `None` in the main checkout
  (detected by `--git-dir` differing from `--git-common-dir`). The code label adds it by folder name:
  `feature-x@3f2a1bc (worktree feature-x)  subject`. `runs show` prints a `Worktree` line.
- **Snapshots.** `refs/repro/snapshots/…` lives in the shared ref store, so a snapshot saved in a
  worktree is visible to `runs show` from any worktree. `save_snapshot` builds its tree from the
  worktree's files (its temporary index is filled from the worktree's working directory).
- **Experiments.** `--experiment SLUG` keeps reading `docs/experiments/` of the checkout it is
  launched from, since that branch's docs are the ones the run belongs to.
- Tests create a real linked worktree in a temporary repository and check: the prefix resolves to the
  main checkout's `artifacts/`; provenance records the worktree's branch, commit, and path; a
  snapshot from the worktree is readable from the main checkout.

### 6. Dashboard

`repro/dashboard.py` (inside `repro`, so the tach boundary holds):

- `dashboard_data(runs, experiments) -> DashboardData` (pure: nodes, edges, groups, panels),
  `render_dashboard(data) -> str` (pure), and `write_dashboard(prefix, docs_dir) -> Path` (I/O), plus
  a click `main`: `uv run python -m repro.dashboard [--prefix P]`, which prints the file's path.
- Output: `{prefix}/dashboard.html`, one self-contained file: inline CSS, inline JS, no library, no
  network request, so it opens offline from disk. Python embeds the data as one JSON blob, with every
  recorded string HTML-escaped in the pre-rendered panels.

**An Obsidian-style force graph, details on click** (the owner's choice):

- **One directed graph of every output, ordered by default.** Nodes are dots; an arrow runs from
  each recorded input (`record.deps`) to the output that used it. The default layout is fixed and
  computed in Python: a node's column is its depth (the longest chain of inputs above it), so the
  graph flows left to right (data, training runs, evaluations) with faint column labels along the
  bottom. Groups (below) stack as bands, each as tall as its fullest column. Within a band's column,
  nodes are ordered by the mean position of their inputs, then by name, so edges cross little. The
  page shows this layout without motion.
- **Float is an option.** A "Float" checkbox (off by default) starts a force simulation from the
  ordered positions, in about a hundred lines of inline JS: repulsion between nodes, springs along
  edges, and a weak pull back toward each node's ordered position, so a floated graph keeps its
  shape. Dragging a node works while floating. Unchecking it returns every node to its ordered
  position. The choice is remembered in `localStorage`.
- In either layout, scroll to zoom and drag the background to pan; hovering a node dims everything
  except it and its neighbors.
- **Groups make branches and worktrees visible** (the owner asked for them to look different). A
  group is a (branch, worktree) pair from the record's provenance; its nodes share one band (one
  cluster when floating), labelled: `main · main checkout`, `feature-x · worktree ../feature-x`. An output with no
  provenance joins an `unknown code` group. Groups stack as horizontal bands, main checkout first,
  their labels at the left edge. Node shape says where the code came from: a filled dot
  for the main checkout, a hollow ring for a worktree, a dashed ring for uncommitted code (a
  snapshot), so the kinds differ by shape and position, not only color.
- **Node size** by kind: data largest, training runs medium, evaluations small. Each node's label
  (shown on hover and when zoomed in) is its short name: the name without `users/<you>/`, plus its
  version; an evaluation's label adds its suite, step, and first metric.
- **Color** follows Calm Systems: the primary color marks the selected node and its edges; nodes,
  edges, and labels are otherwise neutral.
- **Controls above the graph**: a filter box (dims nodes whose name does not match) and an
  experiment picker (dims outputs of other experiments, and shows the picked experiment's summary
  and status from `docs/experiments/<slug>.md` when found).
- **Clicking a node** opens its detail panel below the graph: full `name@version`, state, built when
  and by whom, the code label (branch, commit, worktree, snapshot), note, inputs, recorded config as
  YAML (folded), and, for a training run, its evaluations as a suite × step × metric table. The
  newest training run starts selected.
- Refresh: the experiment launcher and `repro.evaluation.evaluate` call `write_dashboard` after a
  `--run` finishes (also after one that raised, inside a `finally`, so a failed run shows as failed),
  and print `Dashboard: <path>`. A plan (no `--run`) does not write.
- Tests cover the pure parts: nodes, edges, and groups from records (including a worktree and a
  snapshot), escaping of a recorded string holding `<script>`, and the evaluation table. The JS is
  checked by opening the generated page for the toy run.

### 7. Decision records

- `0003-readable-run-names.md`: dated dev versions with a daily count, slugged override names, and no
  fingerprints in output.
- `0004-shared-artifact-store-across-worktrees.md`.
- `0005-static-html-graph-dashboard.md`.

## Constraints

- AGENTS.md: no backward-compatibility shims; update every call site and test; decisions in the same
  change; `uv run python -m repro.docs`, `uv run pytest`, ruff, and `uvx ty@0.0.84 check
  --error-on-warning` pass.
- `repro` imports nothing from `project` or `experiments` (tach, `tests/test_boundaries.py`).
- The working tree holds another session's uncommitted changes (tach, AGENTS.md, docs); they are left
  alone.

## Done when

- The checks above pass.
- `uv run python -m experiments.toy_regression --version dev --sweep "lr=[0.01, 0.1]" --run`, then an
  evaluation of one trial, prints only readable names, and the dashboard lists both trials, the data
  artifact, and the evaluation's metrics.

## Left to the builder

- Exact CSS and layout of the dashboard within the Calm Systems style.
- Wording of messages beyond the examples above.
- How tests fake the date for the daily count.
