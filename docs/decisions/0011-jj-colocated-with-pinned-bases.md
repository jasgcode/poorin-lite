---
date: 2026-12-10
status: adopted
summary: jj, colocated with Git, is the version-control front end; provenance adds bookmark and change ID, and runs pin commits
---

# 0011. jj is the version-control front end, and runs pin their commits

## Decision

The repository is used through jj, colocated with Git; `jj` comes from the pixi environment.
Provenance keeps Git as its plumbing: in a colocated checkout Git's HEAD is jj's `@-` and `git
status` lists the changes in `@`, so a clean tree means an empty `@` and the recorded commit is
`@-`. A calendar-versioned run therefore needs `jj commit` first. `repro/jj.py` adds what Git cannot
say there: `branch` is the bookmark on the nearest ancestor of `@-` that has one, and `change_id`
records jj's change ID. Every `--run` pins its base commit under `refs/repro/bases/`, in plain Git
checkouts too, and `runs show` reports when a run's change has been rewritten since. Parallel agents
get workspaces from `jj workspace add -r @- ../<name>`, which jj 0.46 and later colocate as Git
worktrees, so they share the main checkout's artifact store.

jj keeps rewritten commits reachable through its evolution history even after `jj util gc`, so the
pin guards the cases jj does not: `jj abandon`, a fresh clone, a push.

## Why

The pattern allows for better agentic native development experience.

## Alternatives

- Rewrite provenance on `jj log` templates and require jj: rewrites tested code for no new
  capability, and drops plain-Git clones of the template.
- Require jj but keep the Git plumbing: the same code, minus one check.
- Count a described `@` as committed, or let any run pin `@`: looser than "a calendar run points at
  a commit the owner meant to make".

## Cost if wrong

Low. Plain Git keeps working; dropping jj means removing `repro/jj.py`, `change_id` and the jj
lines in the docs. The base pins are worth keeping either way.
