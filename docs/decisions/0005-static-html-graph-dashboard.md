---
date: 2026-12-08
status: superseded
summary: The dashboard is one static HTML page drawing every output as a directed graph, rewritten after each run
---

# 0005. The dashboard is a static HTML graph rewritten after each run

Superseded by [0008](0008-live-dashboard-server.md).

## Decision

`repro/dashboard.py` writes `{prefix}/dashboard.html`: one file with its styles, data, and script
inline, no library, and no network request. It draws every output as a directed graph, arrows from
inputs to the outputs that used them, in columns by depth (data, training runs, evaluations) and in
one band per branch and place (the main checkout or a worktree, which have different outlines). Node
shape shows main checkout, worktree, or uncommitted code. The layout is computed in Python and still
by default; a "Float" checkbox starts a force layout. Clicking a node shows its record, including a
training run's evaluation scores. The launcher rewrites the page after every `--run`, finished or
failed; `uv run python -m repro.dashboard` writes it on demand.

## Why

It needs no process, server, or account: open the file. Rewriting after each run keeps it current
without a watcher. The owner asked for a graph like Obsidian's, ordered by default, with worktrees
and branches visibly apart.

## Alternatives

- Static Markdown: renders in an editor, but configs and per-run scores get unwieldy, and it cannot
  draw a graph.
- A small local server: always fresh, but someone must start and keep it running.
- A graph library (d3, Cytoscape) from a CDN: less code, but the page would need the network.

## Cost if wrong

Low. The page is a reader over records; replacing it touches only `repro/dashboard.py` and the one
call in the launcher.
