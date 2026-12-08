---
date: 2026-12-08
status: adopted
summary: The dashboard is a read-only local server, shared on the tailnet, that leads with what changed and what worked
---

# 0008. The dashboard is a small local server shared on the tailnet

## Decision

`python -m repro.dashboard serve` runs a read-only HTTP server on `127.0.0.1:8765` (stdlib only).
Every request reads the artifact stores (one or more `--prefix`) and the main checkout's experiment
docs again, so nothing is cached or written. The page leads with a catch-up view since the last
visit, which shows:

- what changed: config and code against the experiment's baseline;
- what worked: the goal metric against the baseline, and the Log's `Expected:` prediction;
- what to look at next: failed, stalled, and unevaluated runs, surprises, and Logs that are behind.

The graph from [0005](0005-static-html-graph-dashboard.md) is a second view. Live runs update every
few seconds from `metrics.jsonl`. W&B stays optional per run (`--wandb`); the dashboard links to it.
`install-service` writes a systemd user unit, and `tailscale serve --bg 8765` shares the server on
the tailnet. It is never exposed with `tailscale funnel`. The launcher no longer rewrites a static
page.

## Why

In the owner's words: "Going to a local server allows for more features and easier ways to
understand the different changes made, so that it is more tractable and extensible."

## Alternatives

- The static file from 0005 with polling added: needs no process, but a page opened from disk cannot
  read the stores, the docs, or other machines' stores. Each new view would also mean rewriting one
  ever-larger file after every run.
- W&B as the only dashboard: good charts, but it does not know the experiment docs, baselines, or
  predictions, and runs without `--wandb` would be invisible.

## Cost if wrong

Low to moderate. The server is a reader over records and docs; `repro/dashboard/` is the only
package that knows it exists. A sign that this was wrong: the service is often down when the owner
looks, or the tailnet link is unusable from a phone.
