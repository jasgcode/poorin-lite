"""The dashboard's commands (python -m repro.dashboard)."""

from repro.dashboard.__main__ import sources_for
from tests.git_repos import add_worktree, init_repo


def test_serve_reads_the_configured_prefix_and_the_main_checkout(tmp_path, monkeypatch):
    repo = init_repo(tmp_path / "repo")
    worktree = add_worktree(repo, tmp_path / "feature-x", "feature-x")
    monkeypatch.setenv("REPRO_PREFIX", str(tmp_path / "store"))
    sources = sources_for((), worktree)
    assert sources.prefixes == (str(tmp_path / "store"),)
    assert sources.checkout == repo.resolve()


def test_serve_takes_several_prefixes_made_absolute(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    sources = sources_for(("here", "/mnt/gpu-box/artifacts"), tmp_path)
    assert sources.prefixes == (str(tmp_path / "here"), "/mnt/gpu-box/artifacts")
    assert sources.checkout is None
