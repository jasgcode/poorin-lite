"""Small Git repositories for tests."""

import subprocess
from pathlib import Path


def git(args: list[str], cwd: Path) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def init_repo(path: Path) -> Path:
    """A repository at ``path`` on ``main`` with one commit of ``f.txt``."""
    path.mkdir(parents=True, exist_ok=True)
    git(["init", "-b", "main"], path)
    git(["config", "user.email", "t@example.com"], path)
    git(["config", "user.name", "tester"], path)
    (path / "f.txt").write_text("hello\n")
    git(["add", "f.txt"], path)
    git(["commit", "-m", "init"], path)
    return path


def add_worktree(repo: Path, path: Path, branch: str) -> Path:
    """A linked worktree of ``repo`` at ``path`` on a new ``branch``."""
    git(["worktree", "add", "-b", branch, str(path)], repo)
    return path
