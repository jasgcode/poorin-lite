---
date: 2026-12-08
status: adopted
summary: tach enforces import boundaries, checked from pytest
---

# 0001. tach enforces import boundaries, checked from pytest

## Decision

`tach.toml` declares three modules: `repro` depends on nothing, `project` on `repro`, and
`experiments` on both. `tests/test_boundaries.py` runs `tach check`, so `uv run pytest` fails on an
import that crosses a boundary. tach's own pytest plugin is turned off (`-p no:tach`).

## Why

AGENTS.md says `repro/` must not import from `src/` or `experiments/`, and nothing checked it. The
repository has no CI or pre-commit hook, and `uv run pytest` is the check every change already
runs, so putting the boundary there enforces it without new tooling. A second test copies
`tach.toml` into a scratch tree with a `repro` → `project` import, so a config that silently
checks nothing also fails.

## Alternatives

- A `uv run tach check` line in AGENTS.md's development commands: relies on someone remembering it.
- A pre-commit hook (`tach install pre-commit`): needs pre-commit, which the project does not use.
- A hand-written test that walks `repro/` with `ast`: reimplements what tach does, and does not
  scale to boundaries inside `src/project` later.

## Cost if wrong

Low. Removing it means deleting `tach.toml`, the test, and the dev dependency.
