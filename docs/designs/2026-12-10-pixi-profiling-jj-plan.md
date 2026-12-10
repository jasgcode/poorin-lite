---
date: 2026-12-10
summary: Plan for the pixi move, the opt-in profile environment, and jj-aware provenance
---

# pixi, opt-in profiling, and jj-aware provenance: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development
> (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run the template on pixi from `pyproject.toml`, add an opt-in `profile` environment with
a benchmark suite, and make provenance correct and durable under colocated jj.

**Architecture:** pixi reads `[project]`, `[dependency-groups]` and `[tool.pixi.*]`; each group is
a feature, and environments compose features in one solve group. Git stays the provenance
plumbing; `repro/jj.py` adds the jj-only facts (bookmark, change ID) and every launch pins its base
commit under `refs/repro/bases/`.

**Tech Stack:** pixi 0.76, conda-forge, jj 0.48 (conda-forge `jujutsu`), pytest-benchmark, py-spy,
Scalene.

**Spec:** [2026-12-10-pixi-profiling-jj-design.md](2026-12-10-pixi-profiling-jj-design.md)

## Global Constraints

- Python `3.13.*`; channel `conda-forge` only; platform `linux-64`.
- ty stays at `0.0.84`; ruff stays at `0.14.3`.
- Past decisions and designs are never rewritten, so their `uv` commands stay.
- Each task is one commit with its decision record; commit only when the owner asks.
- After every task: `pixi run check` passes.

## Review Focus

1. `pixi run check` from a fresh clone with no `.venv`: ty must find the pixi environment.
2. A launch in a colocated repo whose `@-` has no bookmark on any ancestor: `branch` is `None`,
   not an error.
3. A launch where `jj` is absent but `.jj` exists: capture stays best-effort, with no `change_id`.
4. Two launches pinning the same base commit at once: both succeed (the ref already points there).
5. `runs show` on a run from before `change_id` existed: prints as before.

---

### Task 1: pixi environment and tasks

**Files:** Modify `pyproject.toml`, `.gitignore`, `AGENTS.md`, `README.md`, `repro/README.md`,
`docs/README.md`, `tests/conftest.py`, `experiments/toy_regression.py`, and the help text in
`repro/docs.py`, `repro/experiment/runs.py`, `repro/experiment/cli.py`, `repro/evaluation/evaluate.py`,
`repro/dashboard/__main__.py`, `repro/wandb_mirror.py`; `tests/experiment/test_cli.py:504`.
Delete `uv.lock`. Create `pixi.lock`, `docs/decisions/0009-pixi-replaces-uv.md`.

- [ ] Add `[tool.pixi.workspace]`, `[tool.pixi.dependencies]` (`python`, `jujutsu`),
  `[tool.pixi.pypi-dependencies]` (`poorin-lite` editable), environments `default`/`profile`/`wandb`
  in solve group `main`, and tasks `lint`, `docs`, `check`, `crosshair`, `ci` as the design lists.
  Add `ty==0.0.84` to `dev`. Point `[tool.ty.environment] python` at `.pixi/envs/default`.
- [ ] `.gitignore`: `.pixi/`, `.benchmarks/`; drop `.venv/`.
- [ ] Replace each `uv run X` with `pixi run X`, `uvx ty@0.0.84 check` with `pixi run ty check`,
  `uv sync --extra wandb` with `pixi install -e wandb` (and `pixi run -e wandb` to run), in the
  listed files. The `test_cli.py` assertion names the new command.
- [ ] Run `pixi install --all`, delete `uv.lock` and `.venv/`, run `pixi run check`. Expected: pass.
- [ ] Write decision 0009 with the owner's Why; `pixi run docs`.

### Task 2: opt-in profile environment and benchmarks

**Files:** Modify `pyproject.toml` (group `profile`, task `bench` on feature `profile`), `tach.toml`
(exclude `benchmarks`), `AGENTS.md`, `README.md`. Create `benchmarks/conftest.py`,
`benchmarks/test_fingerprint_bench.py`, `docs/decisions/0010-profiling-is-an-opt-in-environment.md`.

- [ ] `test_canonical_json_of_a_nested_config(benchmark)`: benchmarks
  `repro.execution.fingerprint.canonical_json` on a nested frozen dataclass config of about 50 fields
  from `tests/choice_configs.py` or a local one, asserting the result equals a second call's.
- [ ] `pixi run -e profile bench`. Expected: one benchmark passes.
- [ ] `pixi run python -c "import pytest_benchmark"`. Expected: `ModuleNotFoundError`.
- [ ] `pixi run check` does not collect `benchmarks/`. Expected: same test count as before.
- [ ] Docs: the bench, py-spy and Scalene commands, the `ptrace_scope` note. Decision 0010.

### Task 3: jj-aware provenance and base pins

**Files:** Create `repro/jj.py`, `tests/jj_repos.py`, `tests/test_jj_provenance.py`,
`docs/decisions/0011-jj-colocated-with-pinned-bases.md`. Modify `repro/provenance.py`,
`repro/settings.py`, `repro/experiment/cli.py`, `repro/experiment/runs.py`,
`repro/experiment/code_check.py`, `AGENTS.md`, `repro/README.md`, `tach.toml` if `repro.jj` is
exposed (it is not).

**Interfaces:**
- Produces: `read_jj(args: Sequence[str], repo_dir: Path | str | None = None) -> str` (tolerant,
  always passes `--ignore-working-copy`); `uses_jj(repo_dir: Path | None = None) -> bool`;
  `Provenance.change_id: str | None = None`; `BASE_REF_PREFIX = "refs/repro/bases/"`;
  `pin_commit(commit: str, prefix: str, repo_dir: Path | None = None) -> str` (resolves to the full
  hash, writes the ref, returns the full hash; `save_snapshot` uses it);
  `pin_base(provenance: Provenance, repo_dir: Path | None = None) -> None`.

- [ ] `tests/jj_repos.py`: `init_jj_repo(path) -> Path`, a colocated repo with one described commit
  under bookmark `main` and an empty `@`; tests skip when `shutil.which("jj")` is `None`.
- [ ] Failing tests in `tests/test_jj_provenance.py`:
  - `test_a_clean_jj_checkout_records_the_bookmark_and_change_id`: `branch == "main"`,
    `change_id` is 32 lowercase letters, `dirty is False`, `base_commit` is `@-`'s commit.
  - `test_a_non_empty_working_copy_is_dirty`: after writing a file, `dirty is True` and
    `check_code(..., allow_uncommitted=False)` refuses a calendar build.
  - `test_the_bookmark_is_found_on_an_ancestor`: after `jj commit -m second`, `branch == "main"`.
  - `test_no_bookmark_gives_no_branch`: after `jj bookmark delete main`, `branch is None`.
  - `test_a_pinned_base_survives_rewrite_and_gc`: pin, `jj describe -r @- -m reworded`,
    `jj util gc --expire=now`; `git cat-file -t <base>` prints `commit`.
  - `test_runs_show_reports_a_rewritten_change`: `_commit_lines` output names the new commit.
  - `test_a_workspace_shares_the_main_checkout`: `jj workspace add -r @- ../ws`;
    `main_checkout(ws) == repo` and `ws in worktree_tops(repo)`.
  - Git side, in `tests/test_provenance.py`: `test_a_git_checkout_has_no_change_id` and
    `test_pin_base_keeps_a_commit_after_a_rebase_drops_it`.
- [ ] Implement; `pixi run check`. Expected: pass.
- [ ] `launch` in `cli.py` calls `pin_base(launch)` before the runner starts.
- [ ] Refusal advice under jj names `jj commit`. AGENTS.md and `repro/README.md` describe jj use.
  Decision 0011.
