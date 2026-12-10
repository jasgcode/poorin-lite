"""Read jj (Jujutsu) in a checkout it shares with Git (a colocated repository).

Git stays the plumbing for provenance: in a colocated checkout Git's HEAD is the parent of jj's
working-copy commit (``@-``) and ``git status`` lists exactly the changes in ``@``. jj adds what Git
cannot say there: the bookmark the work sits on, and the change ID, which survives rewrites.
"""

import subprocess
from collections.abc import Sequence
from pathlib import Path

# The directory jj keeps at the top level of each workspace.
JJ_DIR = ".jj"
# Read without snapshotting the working copy, so a read never rewrites ``@`` or races a launch.
READ_FLAGS = ("--ignore-working-copy", "--color=never", "--no-pager")


def read_jj(args: Sequence[str], repo_dir: Path | str | None = None) -> str:
    """Raw stdout of ``jj args`` run in ``repo_dir``; "" when jj fails or is not installed."""
    try:
        result = subprocess.run(
            ["jj", *READ_FLAGS, *args], capture_output=True, text=True, errors="replace", cwd=repo_dir
        )
    except FileNotFoundError:
        return ""
    return result.stdout if result.returncode == 0 else ""


def uses_jj(top_level: Path) -> bool:
    """Whether the checkout whose top level is ``top_level`` is a jj workspace."""
    return (top_level / JJ_DIR).is_dir()


def nearest_bookmark(repo_dir: Path | None = None) -> str | None:
    """The bookmark on the nearest ancestor of ``@-`` that has one, first by name; ``None`` if none does."""
    template = 'local_bookmarks.map(|b| b.name()).join("\\n") ++ "\\n"'
    names = read_jj(["log", "--no-graph", "-r", "heads(::@- & bookmarks())", "-T", template], repo_dir).split()
    return min(names) if names else None


def change_id_of(revision: str, repo_dir: Path | None = None) -> str | None:
    """The full change ID of ``revision``, or ``None`` when jj cannot resolve it."""
    return read_jj(["log", "--no-graph", "-r", revision, "-T", "change_id"], repo_dir).strip() or None


def commits_of_change(change: str, repo_dir: Path | None = None) -> list[str]:
    """The full hashes of the visible commits ``change`` now points at: one, or several if it diverged."""
    return read_jj(["log", "--no-graph", "-r", f"change_id({change})", "-T", 'commit_id ++ "\\n"'], repo_dir).split()
