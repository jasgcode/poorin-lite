"""Run Git: read its output tolerantly, or run it and raise on failure."""

import functools
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path


def read_git(args: Sequence[str], repo_dir: Path | str | None = None) -> str:
    """Raw stdout of ``git args`` run in ``repo_dir``; "" when Git fails or is not installed.

    Bytes that are not UTF-8, such as in a file name, decode to U+FFFD instead of raising.
    """
    try:
        result = subprocess.run(["git", *args], capture_output=True, text=True, errors="replace", cwd=repo_dir)
    except FileNotFoundError:
        return ""
    return result.stdout if result.returncode == 0 else ""


def run_git(args: Sequence[str], repo_dir: Path | str | None = None, env: Mapping[str, str] | None = None) -> str:
    """Raw stdout of ``git args`` run in ``repo_dir``, decoded as :func:`read_git` decodes it.

    Raises:
        RuntimeError: Git exits nonzero; the message holds its stderr.
    """
    result = subprocess.run(["git", *args], capture_output=True, text=True, errors="replace", cwd=repo_dir, env=env)
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


@functools.cache
def main_checkout(cwd: Path) -> Path | None:
    """The main checkout of the repository ``cwd`` is in, even from a linked worktree; ``None`` outside Git.

    A linked worktree shares the main checkout's Git directory (``--git-common-dir``), whose parent
    is the main checkout. Cached per directory: the prefix is read many times per launch.
    """
    common = read_git(["rev-parse", "--path-format=absolute", "--git-common-dir"], cwd).strip()
    return Path(common).parent if common else None


def worktree_tops(cwd: Path) -> list[Path]:
    """The top-level directories of the linked worktrees of the repository ``cwd`` is in (not the main checkout)."""
    listing = read_git(["worktree", "list", "--porcelain"], cwd)
    tops = [Path(line.removeprefix("worktree ")) for line in listing.splitlines() if line.startswith("worktree ")]
    return [top.resolve() for top in tops[1:]]  # git lists the main checkout first
