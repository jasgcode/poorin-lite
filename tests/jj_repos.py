"""Small jj repositories, colocated with Git, for tests."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

# jj comes from the pixi environment; a bare pytest without it skips these tests.
requires_jj = pytest.mark.skipif(shutil.which("jj") is None, reason="needs jj on the PATH")


def jj(args: list[str], cwd: Path) -> str:
    """Run jj with a test identity and none of the user's own config."""
    env = {**os.environ, "JJ_USER": "tester", "JJ_EMAIL": "t@example.com", "JJ_CONFIG": os.devnull}
    result = subprocess.run(["jj", "--color=never", *args], cwd=cwd, check=True, capture_output=True, text=True, env=env)
    return result.stdout


def init_jj_repo(path: Path) -> Path:
    """A colocated repository at ``path``: one commit of ``f.txt`` under bookmark ``main``, and an empty ``@``."""
    path.mkdir(parents=True, exist_ok=True)
    jj(["git", "init", "--colocate"], path)
    (path / "f.txt").write_text("hello\n")
    jj(["commit", "-m", "init"], path)
    jj(["bookmark", "create", "main", "-r", "@-"], path)
    return path
