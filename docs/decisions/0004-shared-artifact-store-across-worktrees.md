---
date: 2026-12-08
status: adopted
summary: Every worktree of a repository shares the main checkout's artifacts/ and records its worktree
---

# 0004. Every worktree shares the main checkout's artifacts/

## Decision

With no `REPRO_PREFIX`, the prefix is `artifacts/` in the repository's main checkout, found from
`git rev-parse --git-common-dir`, so a linked worktree writes where the main checkout does. Outside
Git it stays `./artifacts`. Provenance records `worktree`, the linked worktree's path (`None` in the
main checkout), next to the branch and commit Git reports for that worktree; the code label and
`runs show` name it.

## Why

A shared store gives one `runs list`, one dashboard, and one set of calendar outputs, each built
once. Dev outputs from two worktrees cannot collide, because each launch claims its own dated
version ([0003](0003-readable-run-names.md)), and a calendar recipe that differs between worktrees is
refused by the drift check. Snapshot refs already live in the shared ref store.

## Alternatives

- One store per worktree (what `./artifacts` gave by accident): a calendar artifact rebuilds in
  every worktree, `--resume` and `NAME@REF` cannot see a run started in another, and removing a
  worktree deletes its results.
- Require `REPRO_PREFIX` everywhere: one more thing to set in each shell, for the same result.

## Cost if wrong

Low. Setting `REPRO_PREFIX` per worktree restores isolation without code changes.
