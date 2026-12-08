---
date: 2026-12-08
summary: A live dashboard on the tailnet that tracks metrics, mirrors to W&B, and shows what changed and what worked
---

# A live dashboard that pays down comprehension debt

## Intent

Agents now launch runs faster than the owner can follow them. The gap between what has run and
what the owner understands is comprehension debt. The dashboard is the one place to close it:
opened from any device on the owner's tailnet, it shows runs training now and runs already
finished, and it answers three questions first:

1. **What changed** since I last looked?
2. **What worked**: which runs beat their experiment's baseline, and which surprised me?
3. **What should I look at next?**

Weights & Biases is optional for any run but supported first-class: one flag mirrors a run there,
named and linked so either tool leads to the other. The dashboard itself does what a W&B
dashboard does for this project: live curves for a run, and curves of several runs overlaid.

This builds on [the readable-runs design](2026-12-08-readable-runs-design.md): readable
`name@version` identities, the shared artifact store, and the graph dashboard
([decision 0005](../decisions/0005-static-html-graph-dashboard.md)), which this design supersedes.

## Goals

- A run logs metrics with one call, `track(step, metrics)`. The metrics are always written next to
  the run's output and, when the launch asked for it, mirrored to W&B.
- A small local server shows the dashboard. Pages update while runs train, without a reload.
- `tailscale serve` puts the server on the owner's tailnet; a systemd user service keeps it running.
- The page opens on a catch-up view that answers the three questions above; the graph and detail
  panels stay one step away.
- An experiment names its baseline run and its goal metric, and each `Expected:` line starts with a
  word the dashboard can check against the results.

## Non-goals

- Replacing W&B's system metrics, media logging, reports or team sharing.
- Writing anything from the dashboard: it reads the artifact store and the docs, and changes
  nothing. Logging an experiment's results stays in its `Log`.
- Authentication: the tailnet is the access boundary.

## Anti-goals

- Unread counters, streaks, red badges or alarms. The catch-up view states facts and suggests;
  it never scolds or orders (Calm Systems).
- Fingerprints or hashes as the only way something is named on screen.
- A page that is wrong while it looks right: data older than its last refresh says so.
- Anything reachable from the public internet. `tailscale funnel` is never used.
- W&B becoming required: a launch without `--wandb` never imports `wandb`.

## Constraints

- `repro/` must not import `project/` or `experiments/` (tach). New `repro` names that project code
  uses are added to `tach.toml`'s interface in the same commit.
- A value that changes results belongs in the experiment's config; how a run executes is a click
  option. `--wandb` changes only where metrics go, so it is a launch option and stays out of the
  fingerprint.
- No network requests from the page to anything but its own server; no JS or CSS from a CDN.
- Calm Systems tokens and rules for the page; the `dataviz` skill for charts.
- No backward-compatibility shims (AGENTS.md).

## Approaches

The owner chose a small local server over static files with polling.

- **A small local server (chosen).** `python -m repro.dashboard serve` reads the artifact store
  and the experiment docs on each request, so every answer is current. The catch-up view needs
  fresh work on each load (comparing against baselines, reading Logs), and the server is one place
  to do it. Cost: one process to keep running, handled by a systemd user service.
- **Static files and polling.** Tailscale serves a folder; every launch and every `track()` call
  rewrites its data. No process of ours runs, but the dashboard's logic spreads into the training
  path, and a crash between rewrites leaves stale data that looks current.

For W&B, the owner chose support built into `repro` over a helper that each experiment wires up
itself (forgettable, so not first-class) and over uploading finished runs afterwards (no live view).

## Design

### 1. Tracking: `repro/tracking.py`

- `track(step: int, metrics: Mapping[str, float]) -> None` appends one line to
  `{output_path}/metrics.jsonl`: `{"step": 50, "time": "2026-12-08T06:19:00", "metrics": {...}}`,
  flushed on each call so the server sees it at once.
- Training is assumed to be modular and spread out: a step may start threads, worker processes or
  a multi-GPU job (`torchrun`/DDP), and runs may be built on several machines (owner's answer).
  So tracking has an explicit, picklable handle:
  - `current_tracker() -> Tracker` returns the running step's handle. It finds the step through a
    context variable that `run_step` sets around `step.fn` (the runner already copies context
    variables into each step's thread), and raises `RuntimeError` outside a step.
  - `Tracker` is a frozen dataclass: the output path, `name@version`, whether the launch resumes,
    and the W&B settings. It pickles, so a step passes it to the processes it starts.
  - `Tracker.track(step, metrics)` does the work; `track(...)` is `current_tracker().track(...)`
    for the common case of logging from the step's own thread.
  - One process logs each run. With DDP the step calls `track` on rank 0 only; repro does not read
    rank variables itself. `repro/README.md` shows the pattern.
- A fresh launch that rebuilds a mutable (`dev`) output starts a fresh `metrics.jsonl`. A
  `--resume` keeps it: the launcher tells the runner the launch resumes, and the first `track` call
  of the resumed step drops the lines at or past its step before appending, so a run that continues
  from a checkpoint shows one curve, not two (builder's call, settled in review).
- `metrics.jsonl` is part of the output, so it travels with the artifact and needs no new store.
- Experiments switch from `logger.info` of metrics to `track` where the value is a metric (the toy's
  `train/mse`). Logging stays for messages.

### 2. Weights & Biases mirror

- Launch option `--wandb PROJECT` on `build_options`. Without it, nothing touches W&B. With it, the
  launcher fails fast, before building, if the optional `wandb` dependency is missing.
- `wandb` becomes an optional dependency (`uv sync --extra wandb`), imported only inside the
  mirror module: the one guarded import AGENTS.md allows.
- The W&B run opens on a step's first `track` call, so steps that never log (data steps) make no
  W&B run.
  - `name`: the step's `name@version`; `group`: the launch version; `job_type`: data, run or
    evaluation.
  - `config`: the step's config and its provenance (code label, snapshot commit, branch, worktree,
    experiment, note).
  - `tags`: experiment slug, branch and worktree name, when present.
  - `id`: derived from `name@version`, with `resume="allow"`, so `--resume` continues the same
    W&B run instead of starting another.
- When the W&B run opens, `repro` writes `{output_path}/wandb.json` with its URL, project and id.
  The dashboard links to it while the run is still training.
- An evaluation launched with `--wandb` also writes its scores into the evaluated run's W&B
  summary as `{suite}/step-{N}/{metric}`, so W&B can compare runs by held-out scores. If the
  evaluated run has no `wandb.json`, the evaluation logs one line saying so and goes on.
- The W&B run is finished when the step returns, and marked failed when it raises.

### 3. Experiments name a baseline and a goal

- An experiment's header gains two optional fields, checked by `repro.docs`:
  - `baseline: NAME@VERSION`, the run every run of the experiment is compared against.
  - `goal: SUITE METRIC lower` or `goal: SUITE METRIC higher`, e.g.
    `goal: heldout_mse eval/mse lower`. The metric is an evaluation metric, never a training one.
- In an experiment with a `goal`, an `Expected:` line starts with `better`, `worse` or `same`
  (relative to the baseline on the goal metric), then the prose reason. A line without the word is
  allowed, since Log entries are never edited and a goal may be added after some exist; its runs
  get a verdict but no surprise check, and the page says "no prediction to check".
  `docs/README.md`'s template and rules say so.
- A run belongs to the latest Log entry dated on or before the day it was built.
- **Worked** means the run's score on the goal metric beats the baseline's, compared at the
  highest step both have evaluated on the goal's suite, so training longer never wins by itself.
  A run with no such evaluation yet shows "not evaluated yet" and no verdict.
- **Same** means within 1% of the baseline's score (relative). This is a constant in one place.
- **Surprised** means the verdict (`better`, `worse`, `same`) differs from the entry's `Expected:`
  word.

### 4. The server: `repro/dashboard/`

`repro/dashboard.py` (674 lines) becomes a package:

- `graph.py`: today's nodes, edges, groups and ordered layout.
- `catch_up.py`: the three catch-up lists (section 5), computed from runs, metrics and docs.
- `metrics.py`: reading `metrics.jsonl` files.
- `server.py`: the HTTP server.
- `page.py`: the HTML, CSS and JS, served as one page.
- `__main__.py`: the click commands `serve` and `install-service`.

The server:

- Python's `http.server.ThreadingHTTPServer`; no new dependency. It binds `127.0.0.1` only, since
  Tailscale proxies to it. `--port` defaults to a constant (8765).
- GET only:
  - `/`: the page.
  - `/api/state`: the graph, detail panels and catch-up lists as JSON, with a `generated_at` time.
  - `/api/metrics?run=NAME@VERSION`: that run's `metrics.jsonl` as JSON.
- It reads the artifact stores and the docs on each request.
  - **Stores.** `--prefix` may be given more than once, so runs built on other machines show up when
    their store is reachable here (a shared filesystem or a mount). The default is
    `settings.prefix()`. Each run's provenance gains `host` (the machine that built it), and the
    graph groups by host when there is more than one.
  - **Docs.** The main checkout's `docs/` by default (owner's answer). A page control, "Include
    worktrees", also reads each worktree's `docs/` (from `git worktree list`); an experiment found in
    several places uses the copy with the newest Log entry, and the page says which worktree it came
    from. The browser remembers the choice.
- The page polls `/api/state` every 5 seconds while it is visible, and an open chart polls its
  runs' metrics. When a poll fails, the page keeps what it has and says when it last updated.
- The static `dashboard.html` written after each launch is removed, along with
  `_refresh_dashboard` in the launcher: the server replaces it.

### 5. The catch-up view

The page opens here. On a phone it is one column; the graph is a button below it.

- **Since you last looked.** Each browser remembers when its owner last pressed "I'm caught up".
  A first visit shows the last 24 hours. Nothing is marked read by just opening the page.
- **What changed.** Runs started or finished since then, grouped by experiment (or "no
  experiment"). Each run shows what differs from its experiment's baseline: the config values that
  changed and whether the code changed (provenance snapshot commit). Training runs show a small live
  curve of their latest metric.
- **What worked.** For each experiment with a baseline and goal: each new run's score next to the
  baseline's, with its verdict, and "you expected …" when it differs.
- **Look at next.** Facts, each with a link that opens the run:
  - a run that failed;
  - a run still marked running whose `metrics.jsonl` has not grown for 30 minutes;
  - a finished training run with no evaluation;
  - a result that contradicts its `Expected:` line;
  - an experiment whose newest run is newer than its newest Log entry.

### 6. Charts

- Selecting a run in the graph or the catch-up view shows its curves, one chart per metric.
- Selecting several runs (checkboxes in the detail panels, or "compare" on a sweep) overlays them,
  one line per run, labelled by name, not by color alone.
- Inline SVG drawn by the page's own JS; no chart library.

### 7. Running it on the tailnet

- `uv run python -m repro.dashboard install-service` writes a systemd user unit
  (`~/.config/systemd/user/repro-dashboard.service`) that runs `serve` with the current prefix
  and port as absolute values, then prints the two commands that start it and share it:
  `systemctl --user enable --now repro-dashboard` and `tailscale serve --bg 8765`. It runs
  neither itself: sharing on the tailnet is the owner's step.
- `repro/README.md` documents both, says to use `serve` and never `funnel`, and how to stop
  sharing (`tailscale serve reset`).

### 8. Decision record

`docs/decisions/0008-live-dashboard-server.md` supersedes 0005: a local read-only server shared
with `tailscale serve`, instead of a static file. Its `Why`, in the owner's words: going to a local
server allows for more features and easier ways to understand the different changes made, so that
it is more tractable and extensible. 0005's status becomes `superseded`.

## Done means

- All checks in AGENTS.md pass.
- The toy pipeline's training logs `train/mse` with `track`. While it trains, the served page's
  curve grows without a reload.
- With `--wandb` and a W&B login, the toy run appears in W&B under its `name@version` with its
  provenance, and the dashboard links to it; without `--wandb`, `wandb` is never imported.
- A toy experiment doc with a baseline, a goal and an `Expected:` word produces a catch-up view that
  lists the new runs, their verdicts, and a surprise when the word is wrong.
- The page loads through `tailscale serve` from another tailnet device.

## Left to the builder

- Exact layout, wording and chart styling within Calm Systems and the `dataviz` skill.
- The W&B run's `id` derivation, as long as it is stable for one `name@version`.
- How tests fake time for "since you last looked" and the 30-minute stall.

## Sources

None.
