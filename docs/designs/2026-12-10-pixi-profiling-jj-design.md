---
date: 2026-12-10
summary: Move the environment to pixi in pyproject.toml, add an opt-in profiling environment, and record jj-aware provenance
---

# pixi, opt-in profiling, and jj-aware provenance

## Intent

poorin-lite is becoming the owner's general-purpose template for AI research. Three changes, taken
from the tooling of the COSI design, prepare it for that:

1. **pixi replaces uv** as the environment manager, configured inside `pyproject.toml`. AI work
   needs native packages PyPI cannot pin (the CUDA toolkit, NCCL, ffmpeg); pixi pins them from
   conda-forge in one lockfile beside the Python packages, and its tasks give the repository named
   check commands without a separate task runner.
2. **Profiling and benchmarking tools are an explicit opt-in**: a `profile` environment holding
   pytest-benchmark, py-spy and Scalene that a plain install never pulls in.
3. **jj (Jujutsu), colocated with Git, becomes the version-control front end.** Provenance must
   still name the exact code a run ran, although jj rewrites commits routinely.

Each lands as its own commit, in that order.

## Goals

- One file, `pyproject.toml`, declares the environments, their dependencies and the tasks.
- `pixi run check` runs every check AGENTS.md lists today; `pixi run ci` adds the slow ones.
- `pixi run -e profile bench` runs benchmarks; the default environment cannot import their tools.
- In a colocated jj repository, every provenance field that works under Git still fills in, and a
  run's code stays reachable after `jj describe`, `squash`, `rebase` and `jj util gc`.
- A plain-Git clone of the template keeps working unchanged.

## Non-goals

- No CUDA, PyTorch or other native dependency yet. The design leaves room for them
  (`[tool.pixi.system-requirements]`, conda dependencies per feature) without adding any.
- No `--profile` flag on the launcher. Profiling is a tool reached for on the side until a real job
  needs its profile kept with its run.
- No agent-harness hooks or new ruff rules; they are a separate change.
- No jj-native rewrite of `repro/git.py`: Git stays the plumbing.

## Anti-goals

- A profiling tool reachable from the default environment, or a default `pytest` run that fails
  because the profile environment is missing.
- A calendar-versioned run whose code a later jj rewrite or garbage collection can lose.

## Approaches

**Environment.** Considered: stay on uv and add `just` for tasks; pixi with a separate
`pixi.toml`; pixi inside `pyproject.toml`. Chosen: **pixi inside `pyproject.toml`**. uv cannot pin
conda packages, and `just` would be a second tool for what pixi tasks already do; a separate
`pixi.toml` splits the project's configuration across two files.

**Profiling.** Considered: tools in the dev group; a launcher `--profile` flag that keeps profiles
with runs; an opt-in environment with a benchmark suite outside `tests/`. Chosen: **the opt-in
environment**, because the owner asked that the tools be an explicit opt-in.

**jj.** Considered: (1) keep the Git plumbing and add a jj layer where `.jj` exists; (2) rewrite
provenance on `jj log` templates and require jj; (3) require jj but keep the Git plumbing. Chosen:
**(1)**. In a colocated repository the Git plumbing already gives the right answers for the commit,
tree and dirty state; (2) rewrites tested code for no new capability and drops plain-Git users,
and (3) saves only one check.

**What counts as committed under jj.** Considered: `@` is empty; `@` has a description; anything,
with every run pinning `@`. Chosen: **`@` is empty**: all changes sit in a commit below the working
copy, the `jj commit` flow. This keeps today's rule that a calendar run points at a commit the
owner meant to make.

## Design

### 1. pixi in `pyproject.toml`

- `[tool.pixi.workspace]`: channel `conda-forge`, platform `linux-64`.
- `[tool.pixi.dependencies]`: `python = "3.13.*"` and `jujutsu`, pinned in `pixi.lock`, so `jj` is
  on the PATH of every `pixi run`.
- `[tool.pixi.pypi-dependencies]`: the project itself, editable. `[project] dependencies` stay the
  one list of runtime packages; pixi reads them.
- `[dependency-groups] dev` stays and gains `ty==0.0.84` (today run through `uvx`). pixi maps each
  dependency group and each optional dependency to a feature of the same name.
- Environments, all in one solve group so shared packages resolve to one version:
  - `default`: features `dev`.
  - `profile`: `dev` and `profile`.
  - `wandb`: `dev` and `wandb` (replaces `uv sync --extra wandb`).
- Tasks:

  | Task | Runs |
  |---|---|
  | `lint` | `ruff check --fix . && ruff format .` |
  | `docs` | `python -m repro.docs` |
  | `check` | `ruff check .`, `ruff format --check .`, `ty check --error-on-warning`, `pytest` |
  | `crosshair` | the CrossHair profile command AGENTS.md lists today |
  | `ci` | `check`, then `crosshair`, then `pixi lock --check` |
  | `bench` (profile feature only) | `pytest benchmarks` |

- `uv.lock` is deleted and `pixi.lock` committed. `.pixi/` is ignored.
- `[tool.ty.environment] python` points at `.pixi/envs/default`.
- Every `uv run …` and `uv sync …` in AGENTS.md, `README.md`, `repro/README.md`, `docs/README.md`
  and the help text of `repro.docs`, `repro.experiment`, `repro.dashboard` and `repro.wandb_mirror`
  becomes its `pixi run …` form. The dashboard's systemd unit runs `pixi run` too.
- Decision record: pixi replaces uv.

### 2. The opt-in `profile` environment

- `[dependency-groups] profile`: pinned `pytest-benchmark`, `py-spy`, `scalene`.
- `benchmarks/` at the repository root, outside `testpaths`, so `pixi run check` never collects it.
  It holds a `conftest.py` and one benchmark of the fingerprint encoder, repro's own hot path, as
  the pattern to copy.
- `pixi run -e profile bench -- --benchmark-autosave` saves a baseline;
  `-- --benchmark-compare --benchmark-compare-fail=mean:10%` fails on a regression. Baselines go in
  `.benchmarks/`, which is ignored: a timing belongs to one machine.
- `tach.toml` excludes `benchmarks/` as it does `tests/`.
- README and AGENTS.md give the commands, including
  `pixi run -e profile py-spy record -o profile.svg -- python …` and
  `pixi run -e profile scalene …`, and note that attaching py-spy to a running process (`--pid`)
  needs `sudo` while `kernel.yama.ptrace_scope` is 1.
- Decision record: profiling tools are an opt-in environment.

### 3. jj-aware provenance

Verified on jj 0.48 in a scratch colocated repository:

- Git's HEAD is detached at `@-`, and `git status` lists exactly the changes in `@`. So the existing
  dirty check already means "`@` is not empty", and `base_commit` is `@-`.
- `jj workspace add` creates a Git worktree beside the workspace (jj ≥ 0.46, Git ≥ 2.42), so
  `main_checkout`, `worktree_tops` and the shared artifact store work unchanged. Create workspaces
  with `-r @-`; the default starts from the root commit.
- After a rewrite, the old commit is hidden and kept only by `refs/jj/keep/*`, which `jj util gc`
  may drop.

Changes:

- `repro/jj.py`: `read_jj(args, repo_dir)`, tolerant like `read_git` (`""` when jj fails or is
  absent), and `uses_jj(repo_dir)`, true when the checkout's top level holds `.jj`.
- `Provenance.branch`: under jj, the bookmark on the nearest ancestor of `@-` that has one
  (`heads(::@- & bookmarks())`); several on one commit give the first by name. jj exports
  bookmarks to `refs/heads/`, so `runs show`'s "has moved N commits past it" keeps working.
- `Provenance.change_id`, new: the jj change ID of `@-`, or `None` under plain Git. It survives
  rewrites, so a run can be followed to the commit that change is now.
- Pinning: every launch pins its base commit under `refs/repro/bases/<commit>`, as snapshots are
  pinned under `refs/repro/snapshots/`, sharing one helper. jj ignores refs outside
  `refs/heads` and `refs/tags`, so the pins never appear in `jj log`. Git users gain the same
  protection against rebases.
- `runs show`: prints the change ID, and when that change now points at a different commit, says
  so ("rewritten since: now abc1234").
- `--run` under jj refuses a non-empty `@` with jj's words: "commit your changes (`jj commit`)".
- AGENTS.md: "Commit before running" names `jj commit`, and workspaces for parallel agents use
  `jj workspace add -r @- ../<name>`.
- Decision record: jj, colocated, is the version-control front end, and runs pin their base
  commits.

## Done means

- `pixi run check` and `pixi run ci` pass; `uv` appears nowhere in the repository.
- In the default environment, `import pytest_benchmark` fails; `pixi run -e profile bench` passes
  and writes a baseline.
- Tests, in temporary colocated jj repositories (skipped when `jj` is absent from the PATH): a
  clean `@` gives the bookmark and change ID; a non-empty `@` is dirty and refused for a calendar
  run; after `jj describe -r @-` and `jj util gc`, the run's base commit still resolves and
  `runs show` reports the rewrite; a `jj workspace add` workspace shares the main checkout's store.
- The same tests' Git variants pass unchanged.

## Left to the builder

- Exact pinned versions of the new packages, at their latest releases.
- Task names beyond those listed, and whether `check` runs its steps through pixi's `depends-on`.
- The wording of messages and help text.
- Whether base pins are pruned with snapshot pins, as long as no pin of a run that still has a
  record is removed.

## Sources

None.
