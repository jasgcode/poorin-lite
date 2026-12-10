# Agent Guidelines

This repository is a research project started from poorin-lite, a template carrying Poorin's
reproducibility and experiment-tracking layer. `README.md` describes the workflow: artifacts,
versions, the launcher, run references, and evaluation.

## Development

```bash
# Every check: ruff, the format check, ty (errors and warnings fail), and the tests (CPU).
# Run it before calling a change done.
pixi run check

# Lint and format
pixi run lint

# Property tests under CrossHair's solver (slow; run after changing repro/execution/fingerprint.py
# or recorded_config.py)
pixi run crosshair

# check, crosshair, and a check that pixi.lock matches pyproject.toml
pixi run ci

# Regenerate docs/index.md after changing anything under docs/ (the tests check it)
pixi run docs
```

Profiling is opt in: the `profile` environment holds pytest-benchmark, py-spy and Scalene
(`pixi run -e profile bench`, `pixi run -e profile py-spy record ...`); README.md has the commands.
Write profiles to `profiles/`, which is gitignored.

- Python 3.13. pixi manages the environment from `pyproject.toml`: `[project]` and
  `[dependency-groups]` list the packages, `[tool.pixi.*]` the conda packages, environments and
  tasks. Run everything through `pixi run`; `pixi run -e wandb ...` adds W&B.
- Dependencies may be upgraded freely. Each dependency change is its own commit, and its
  `pixi.lock` diff is checked for versions that moved without being asked.
- Version control is jj, colocated with Git (`jj` is in the pixi environment). Give each parallel
  agent its own workspace: `jj workspace add -r @- ../<name>`.
- Commit before running a calendar-versioned experiment (`jj commit`, leaving `@` empty): `--run`
  refuses to build one from uncommitted code. A dev run saves uncommitted code as a snapshot commit.
  `pixi run python -m repro.experiment.runs show NAME@VERSION` shows the code behind a run.

## Project docs

`docs/` holds the project's decisions, experiments, and designs; `docs/README.md` has the full
rules and a template for each kind.

- Read `docs/index.md` at the start of a task. Open only the files it points to.
- Add a decision (`docs/decisions/NNNN-<slug>.md`) when a change chooses between options, in the
  same commit as the change. Never rewrite a past decision; supersede it with a new one. Ask the
  owner for its `Why` rather than writing one yourself.
- Work on an experiment through its file. Open `docs/experiments/<slug>.md` before its first run,
  launch with `--experiment <slug>`, append dated entries to its `Log` as results arrive, and close
  it with a `Conclusion` that cites runs by `name@version`. A dead end closes too, saying why.
  Before launching, ask the owner what they expect and record it as the entry's `Expected:` line.
- Write specs and implementation plans to `docs/designs/` (`YYYY-MM-DD-<slug>-design.md`,
  `YYYY-MM-DD-<slug>-plan.md`), not to the repository root or `docs/superpowers/`.
- Add each newly cited source to `docs/bibliography.md` in the same commit.
- `docs/` is the canonical copy of every doc, including ones exported from elsewhere.
- Run `pixi run docs` before committing a change under `docs/`.

## Communication & Commits

- NEVER SAY "You're absolutely right!"
- Commit only when asked. Never push unless asked.
- Commit titles are imperative, at most 72 characters, with a `[scope]` prefix such as
  `[repro]` or `[project]`. The body states what changed and why.
- NEVER credit yourself in commit messages: no `Co-Authored-By` trailer, no "Generated with …"
  line, no emoji attribution, even if a tool default suggests one.

## Code Style

- All imports at the top of the file. No local imports except to break circular dependencies or guard optional deps. No `TYPE_CHECKING` guards — fix cycles structurally via protocols.
- Prefer top-level functions over classes when code does not mutate shared state. Reduce deep inheritance hierarchies.
- Use early returns to reduce nesting.
- Document public APIs with concise Google-style docstrings. Skip docstrings on trivial functions with clear names.
- Prefer `dataclasses.replace` over mutating config arguments in-place.
- Prefer logging over `print` (except in scripts and debugging).
- Resolve environment-dependent defaults once and fail fast on unknown inputs.
- No ad-hoc compatibility hacks (`hasattr(m, "old_attr")`); update code consistently.
- Prefer small concrete helpers over abstraction that adds indirection without reuse. Start simple; abstract only under real pressure.
- Delete dead code: unused parameters, stale options, old experiments.
- Top-level constants for magic strings/numbers.
- Separate computation from I/O (split compute from upload/write).
- Use context managers for resource lifecycle.

## Naming

- No `*_utils.py` — use descriptive names like `text_cleaning.py`.
- Function names should reflect return types (`probe_task` → `task_status`).
- No `_s` suffix for seconds (assumed in this codebase). No abbreviations like `exe` — use `exec` or full words.

## Types & Data Structures

- Dataclass/namedtuple over raw dicts. `StrEnum` over string keys.
- Use `Protocol` for decoupling; avoid hard-coupling to concrete types.
- Avoid `X | str` unions that require `isinstance` checks — pick one input type.
- Replace compound booleans encoding state with an enum.

## Configuration

- No `default_*` wrappers that obscure underlying mechanisms.
- Force explicit specification of critical parameters (no silent defaults).
- Centralize defaults in one canonical location.
- Prefer explicit constructor/config parameters over env vars.
- Composition over inheritance: embed sub-configs, don't subclass.
- A value that changes results belongs in the experiment's config, where `--set` reaches it and
  the fingerprint records it; a click option or runtime arg is for how a run executes.

## API Design

- Accept only what's necessary. Replace boolean flags with meaningful parameters (e.g., `num_workers: int` instead of `parallel: bool`).
- Use separate classes over boolean flags for variant behavior.
- Normalize inputs to a standard format once at the boundary, not throughout.

## Error Handling

- Let exceptions propagate by default.
- Only catch to add meaningful context and re-raise, or to intentionally alter control flow.
- NEVER swallow exceptions unless specifically requested.
- Assert liberally; prefer `raise ValueError` over silent fallbacks.

## Deprecation

**NO BACKWARD COMPATIBILITY**: Update all call sites instead. Only add compatibility shims if the user explicitly requests it.

## Comments

- Write comments for module/class-level behavior or subtle logic. Do not restate the code.
- Delete stale comments immediately on discovery.
- Inline comments to clarify non-obvious boolean arguments.

## LLM-Generated Code Pitfalls

Watch for and eliminate these patterns in generated code:
- Over-protective try/except and defensive None checks
- Tautological and guard-mirroring tests (type exists, constant has value, nonpositive scalar
  raises without a regression or public compatibility contract)
- Verbose/redundant docstrings and `__all__` in `__init__.py`
- Boolean dispatch instead of separate classes
- Environment variables instead of explicit parameters

## Code Reuse

Before writing any utility function, helper, or data structure, search `repro/` and
`project/`, then `pyproject.toml` for available third-party packages. If a suitable
implementation exists, use it. Do not create parallel implementations.

`repro/` must not import from `project/` or `experiments/`; project code imports `repro`, never the
other way, and only the names `tach.toml` lists under `[[interfaces]]`. `tests/test_boundaries.py`
enforces both; add a `[[modules]]` entry there when you add a top-level package, and widen the
interface in the same commit as the code that first needs a new `repro` name.

## Testing

- Test behavior, not implementation: a test names the change that would make it fail.
- No tautological tests that restate a constant or a type.
- Prefer real objects and small fakes over mocks; never assert on a mock's own behavior.
- No sleeps to wait for work; synchronize on events, barriers, or the result.
- Always fix tests you broke. Do not relax tolerances or hack around failures.
