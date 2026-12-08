import os

from repro.settings import prefix
from tests.git_repos import add_worktree, init_repo


def test_the_prefix_is_absolute_and_defaults_to_artifacts(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("REPRO_PREFIX", raising=False)
    assert prefix() == os.path.join(str(tmp_path), "artifacts")

    monkeypatch.setenv("REPRO_PREFIX", "runs/here")
    assert prefix() == os.path.join(str(tmp_path), "runs", "here")

    monkeypatch.setenv("REPRO_PREFIX", "/abs/prefix")
    assert prefix() == "/abs/prefix"


def test_the_prefix_in_a_linked_worktree_is_the_main_checkouts_artifacts(tmp_path, monkeypatch):
    main = init_repo(tmp_path / "main")
    linked = add_worktree(main, tmp_path / "linked", "feature-x")
    monkeypatch.delenv("REPRO_PREFIX", raising=False)
    monkeypatch.chdir(linked)
    assert prefix() == os.path.join(str(main), "artifacts")
    monkeypatch.chdir(main)
    assert prefix() == os.path.join(str(main), "artifacts")


def test_repro_prefix_wins_over_the_checkout(tmp_path, monkeypatch):
    main = init_repo(tmp_path / "main")
    monkeypatch.chdir(main)
    monkeypatch.setenv("REPRO_PREFIX", "/abs/prefix")
    assert prefix() == "/abs/prefix"
