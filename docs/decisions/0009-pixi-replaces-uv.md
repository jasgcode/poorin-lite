---
date: 2026-12-10
status: adopted
summary: pixi, configured in pyproject.toml, replaces uv as the environment manager and task runner
---

# 0009. pixi replaces uv

## Decision

pixi manages the environment, configured in `pyproject.toml`: `[project]` and `[dependency-groups]`
list the Python packages as before, and `[tool.pixi.*]` adds the conda-forge packages (Python
3.13, jj), the environments (`default`, `profile`, `wandb`, one solve group) and the tasks
(`check`, `lint`, `docs`, `crosshair`, `ci`). `pixi.lock` replaces `uv.lock`, and `.pixi/envs/default`
replaces `.venv`. ty is a pinned dev dependency (`ty==0.0.84`) instead of a `uvx` call.

## Why

Pixi allows for more holistic environment setup.

## Alternatives

- Stay on uv and add `just` for tasks: uv pins only PyPI packages, so native dependencies such as
  the CUDA toolkit, NCCL or ffmpeg stay outside the lockfile, and `just` is a second tool for what
  pixi tasks do.
- pixi with its own `pixi.toml`: splits the project's configuration across two files.

## Cost if wrong

Medium. Going back means restoring a `uv.lock`, moving the tasks to documented commands or a
task runner, and changing every `pixi run` in the docs and help text back.
