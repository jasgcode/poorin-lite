"""Provenance in a checkout colocated with jj: Git answers for the code, jj for the bookmark and change."""

import dataclasses
import re

from repro.experiment.code_check import CodeCheck, CodeVerdict, refusal
from repro.experiment.runs import _commit_lines
from repro.git import main_checkout, worktree_tops
from repro.provenance import Provenance, pin_base
from repro.settings import BASE_REF_PREFIX
from tests.git_repos import git
from tests.jj_repos import init_jj_repo, jj, requires_jj

pytestmark = requires_jj

CHANGE_ID = re.compile(r"[k-z]{32}")


def _parent(repo, template: str) -> str:
    return jj(["log", "--no-graph", "-r", "@-", "-T", template], repo)


def test_a_clean_jj_checkout_records_the_bookmark_and_change_id(tmp_path):
    repo = init_jj_repo(tmp_path)

    p = Provenance.capture(repo)

    assert (p.dirty, p.branch) == (False, "main")
    assert p.change_id == _parent(repo, "change_id")
    assert CHANGE_ID.fullmatch(p.change_id)
    assert _parent(repo, "commit_id").startswith(p.base_commit)


def test_a_non_empty_working_copy_is_dirty_and_refused_with_jj_advice(tmp_path):
    repo = init_jj_repo(tmp_path)
    (repo / "g.txt").write_text("new\n")

    p = Provenance.capture(repo)
    message = refusal(CodeCheck(p, ("toy/train@2026.12.10",), CodeVerdict.REFUSED))

    assert p.dirty
    assert p.uncommitted == ("?? g.txt",)
    assert "jj commit" in message


def test_the_bookmark_is_found_on_an_ancestor(tmp_path):
    repo = init_jj_repo(tmp_path)
    (repo / "g.txt").write_text("second\n")
    jj(["commit", "-m", "second"], repo)

    assert Provenance.capture(repo).branch == "main"


def test_without_a_bookmark_there_is_no_branch(tmp_path):
    repo = init_jj_repo(tmp_path)
    jj(["bookmark", "delete", "main"], repo)

    p = Provenance.capture(repo)

    assert p.branch is None
    assert p.change_id is not None


def test_a_pinned_base_survives_a_rewrite_and_gc(tmp_path):
    repo = init_jj_repo(tmp_path)
    p = Provenance.capture(repo)
    base = _parent(repo, "commit_id")

    pin_base(p, repo)
    jj(["describe", "-r", "@-", "-m", "reworded"], repo)
    jj(["op", "abandon", "..@-"], repo)
    jj(["util", "gc", "--expire=now"], repo)
    git(["gc", "--prune=now", "--quiet"], repo)

    assert git(["rev-parse", f"{BASE_REF_PREFIX}{base}"], repo).strip() == base
    assert git(["cat-file", "-t", base], repo).strip() == "commit"
    assert "repro" not in jj(["bookmark", "list", "--all"], repo)


def test_runs_show_reports_a_rewritten_change(tmp_path, monkeypatch):
    repo = init_jj_repo(tmp_path)
    p = Provenance.capture(repo)
    base = _parent(repo, "commit_id")
    jj(["describe", "-r", "@-", "-m", "reworded"], repo)
    now = _parent(repo, "commit_id")
    monkeypatch.chdir(repo)

    lines = _commit_lines(p, base)

    assert f"  Change       {p.change_id[:12]}" in lines
    assert any(line.strip() == f"rewritten since: now {now[:12]}" for line in lines)


def test_an_unrewritten_change_reports_no_rewrite(tmp_path, monkeypatch):
    repo = init_jj_repo(tmp_path)
    p = Provenance.capture(repo)
    monkeypatch.chdir(repo)

    lines = _commit_lines(p, _parent(repo, "commit_id"))

    assert not any("rewritten" in line for line in lines)


def test_a_record_from_before_change_ids_shows_no_change_line(tmp_path, monkeypatch):
    repo = init_jj_repo(tmp_path)
    p = dataclasses.replace(Provenance.capture(repo), change_id=None)
    monkeypatch.chdir(repo)

    assert not any("Change" in line for line in _commit_lines(p, _parent(repo, "commit_id")))


def test_a_jj_workspace_shares_the_main_checkout(tmp_path):
    repo = init_jj_repo(tmp_path / "main")
    workspace = tmp_path / "ws"
    jj(["workspace", "add", "-r", "@-", str(workspace)], repo)

    assert main_checkout(workspace) == repo.resolve()
    assert workspace.resolve() in worktree_tops(repo)
    assert Provenance.capture(workspace).change_id == _parent(repo, "change_id")
