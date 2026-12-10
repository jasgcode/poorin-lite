---
date: 2026-12-10
status: adopted
summary: pytest-benchmark, py-spy and Scalene live in an opt-in pixi environment, with benchmarks outside the tests
---

# 0010. Profiling is an opt-in environment

## Decision

A `profile` dependency group holds pinned pytest-benchmark, py-spy and Scalene, and only the
`profile` pixi environment includes it (`pixi run -e profile ...`). Benchmarks live in
`benchmarks/`, outside `testpaths`, so `pixi run check` never collects them; `pixi run -e profile
bench` runs them. Baselines (`.benchmarks/`) and profiles (`profiles/`) are gitignored. The launcher
has no `--profile` flag.

## Why

Important for makesure my bottleneck isnt code performance.

## Alternatives

- The tools in the dev group: every environment would install them, and the benchmarks would run
  with the tests.
- A launcher `--profile` flag that keeps a profile with its run: worth adding once a real job needs
  its profile explained later.

## Cost if wrong

Low. The group, the environment, `benchmarks/` and the README section can be removed or folded
into the dev group.
