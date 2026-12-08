---
date: 2026-12-08
status: adopted
summary: tach limits project code to repro's documented API; project/ moves out of src/ so tach checks it
---

# 0002. tach limits project code to repro's public interface

## Decision

`tach.toml` gains an `[[interfaces]]` entry for `repro`. `project` and `experiments` may import
only the names it lists: the API `repro/README.md` documents, which is also everything they
imported when this was decided. The rest of `repro` (the step runner, status files, cache state,
code check, provenance, record I/O) is internal. `repro`'s own modules and `tests/` are not
restricted. `tests/test_boundaries.py` adds a scratch tree whose project code imports one
exposed and one internal name, and fails unless tach flags only the internal one.

`src/project/` moves to `project/`, and `source_roots` becomes `["."]`.

## Why

[0001](0001-tach-enforces-import-boundaries.md) keeps `repro` from importing project code. It says
nothing about how much of `repro` project code may reach into. Without a listed interface, an
experiment that calls `StepRunner` or writes a record by hand ties itself to internals that
`repro` should be free to change.

While adding the interface test, it passed on some runs and failed on others. With
`source_roots = [".", "src"]`, `src/project/toy.py` lies under both roots. tach resolves it as
either `project.toy` or `src.project.toy` from one run to the next, and the second belongs to no
module, so its imports go unchecked. On a copy of the repository, an internal import added to
`src/project` was caught in 6 of 20 runs, and a `project` → `experiments` import in 4 of 20. 0001's
check therefore missed most violations inside `src/project`. With one source root, both were
caught in 20 of 20 runs.

## Alternatives

- Move `repro/` and `experiments/` into `src/` instead: also gives one source root, with a
  larger diff and every path in the docs changed.
- Exclude `src` from the `.` root: tach's `exclude` drops the files from every root, so
  `src/project` would not be checked at all.
- Expose `repro`'s subpackages whole (`execution.*`): checks nothing inside them, which is where
  the internals are.

## Cost if wrong

Low. Widening the interface is one line in `tach.toml`, in the same commit as the code that needs
the new name. Undoing the move is a `git mv` and the paths in `pyproject.toml`, `tach.toml`,
`README.md`, `AGENTS.md`, and `repro/README.md`.
