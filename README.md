# poorin-lite

Johnalberts more minimal research template carrying the reproducibility and experiment-tracking layer of Poorin (a
fork of Marin): artifacts addressed by `name@version`, recipe fingerprints, recorded provenance,
dev and calendar versions, an experiment launcher, run references, and an evaluation contract.
Copy it to start a project; the copy is yours.

Why it is built this way: [design philosophy](docs/DESIGN.md).

## Start a project

```bash
git clone poorin-lite my-project && cd my-project
rm -rf .git && git init -b main
mv project my_project
# Rename `project` to `my_project` in pyproject.toml (`packages`, isort's `known-first-party`,
# ty's `include`), in tach.toml (`[[modules]]`), and in the imports (`from project.toy import ...`), and set `[project] name`.
pixi install
pixi run check
```

[pixi](https://pixi.sh) installs Python and every package from `pixi.lock`. Clone rather than
copy: a copied `.pixi/` keeps scripts that run the template's interpreter, and a copy brings along
`artifacts/`.

`repro/settings.py` holds the names a project may change: the prefix variable (`REPRO_PREFIX`,
default `artifacts/` in the main checkout, which every linked worktree shares) and the git ref namespace for dev snapshots.

## Layout

| Path | Holds |
|---|---|
| `repro/` | the workflow: artifacts, the launcher, run references, evaluation ([design and API](repro/README.md)) |
| `project/` | your code: models, environments, losses, checkpoint types, suites |
| `experiments/` | pipelines that wire `project/` code into artifact steps |
| `tests/` | tests for all three |
| `docs/` | decisions, experiments, and designs ([rules](docs/README.md), [index](docs/index.md)) |

## The workflow

An experiment is a function that returns `ArtifactStep` handles; `build_options` turns it into a
command.

```bash
pixi run python -m experiments.toy_regression --version dev            # print the plan
pixi run python -m experiments.toy_regression --version dev --run      # build it
pixi run python -m experiments.toy_regression --resume 2026-12-08 --run   # continue today's first dev run
pixi run python -m experiments.toy_regression --version 2026.10.17 --run   # a calendar version, from committed code
pixi run python -m experiments.toy_regression --version dev --set lr=0.1 --run
pixi run python -m experiments.toy_regression --version dev --sweep "lr=[0.01, 0.1]" --run
pixi run python -m experiments.toy_regression --version dev --experiment toy-lr --run   # a run for docs/experiments/toy-lr.md
pixi run python -m repro.experiment.runs list
pixi run python -m repro.experiment.runs show toy-regression/train@latest
pixi run python -m repro.evaluation.evaluate toy-regression/train@latest --suite heldout_mse --steps all --version dev --run
pixi run python -m repro.dashboard serve                                # the live dashboard on 127.0.0.1:8765
```

- A **dev** version (`dev`, `probe-dev`) becomes the launch's date and count that day
  (`2026-12-08-dev`, then `2026-12-08-2-dev`), lives under `users/<you>/`, rebuilds every time, and
  saves uncommitted code as a snapshot commit.
- A **calendar** version (`2026.10.17`) is built once and served from cache after; it refuses
  uncommitted code unless `--allow-uncommitted` is passed.
- Each output holds `.artifact.json`: the recipe's config and fingerprint, its dependencies by
  `name@version`, and the code that built it. A changed recipe under an existing output is
  refused; `--accept-drift NAME` keeps the old output.

## Adding options

- **One experiment:** stack `@click.option` above `@build_options`; the value arrives as an
  argument (see `--log-every` in `experiments/toy_regression.py`).
- **Every experiment in a project:** write a decorator that stacks the project's options with
  `build_options`, or edit `repro/experiment/cli.py`.
- **A `runs` subcommand:** add a function with `@main.command()` in `repro/experiment/runs.py`.

The rule that keeps runs reproducible: **a value that changes results belongs in the config**,
where `--set` and `--sweep` reach it, so it enters the fingerprint, the run's name, and
`runs show`. A click option is for what only changes how a run executes: the device, worker
counts, logging, rendering. Pass such a value into the step as a runtime arg
(`ctx.runtime_arg(...)`), which stays out of the fingerprint.

## Evaluation

A training run's artifact type implements `suites()`, naming the `Suite` classes that can score
its checkpoints (`checkpoints/step-N/`). A suite is a frozen dataclass whose fields are the
evaluation's recipe; `check` refuses a run it cannot read, and `evaluate` returns an `EvalResult`.
Each evaluation is an artifact of its own, read back with `repro.evaluation.evaluate.eval_results`.
Wrap training and evaluation in `repro.accelerator.exclusive_accelerator`, since the runner builds
independent steps as threads of one process.

## Development

```bash
pixi run check    # ruff, ty and the tests
pixi run lint     # fix lint and format
pixi run ci       # check, plus the CrossHair properties and the lockfile check
```

### Profiling and benchmarks (opt in)

The `profile` environment holds pytest-benchmark, py-spy and Scalene. The default environment
never installs them; pixi installs the `profile` environment the first time a command names it.

```bash
pixi run -e profile bench                                    # benchmarks/, outside the test suite
pixi run -e profile bench --benchmark-autosave               # save a baseline in .benchmarks/
pixi run -e profile bench --benchmark-compare --benchmark-compare-fail=mean:10%   # fail on a 10% regression
pixi run -e profile py-spy record -o profiles/run.svg -- python -m experiments.toy_regression --version dev --run
pixi run -e profile scalene run -o profiles/run.json -m experiments.toy_regression --version dev --run
pixi run -e profile scalene view profiles/run.json           # open the Scalene report
```

Baselines (`.benchmarks/`) and profiles (`profiles/`) are gitignored: each belongs to one machine. A benchmark is a pytest test that takes the `benchmark` fixture;
`benchmarks/test_fingerprint.py` is the pattern. py-spy samples a process it starts from outside,
with no code changes. Attaching it to a process already running (`py-spy dump --pid`) needs `sudo`
while `kernel.yama.ptrace_scope` is 1, the Ubuntu default.
