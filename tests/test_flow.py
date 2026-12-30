"""The branch flow (docs/RELEASING.md, "Branches"): the check of pull requests into main, and the pull
requests that only move a branch, left out of the release's name and notes."""

import importlib.util
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

ROOT = Path(__file__).parents[1]
REPO = "fernandoaugusto21/TerrascopeBr"
spec = importlib.util.spec_from_file_location("release_name", ROOT / "packaging" / "windows" / "release_name.py")
release_name = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release_name)
BASH = shutil.which("bash")


def _pull(number, branch, head_repo=REPO, title="T"):
    return {"repo": REPO, "number": number, "title": title, "branch": branch, "head_repo": head_repo, "body": "", "url": ""}


def test_the_workflow_is_the_copy_kept_for_the_other_repositories():
    assert (ROOT / ".github/workflows/flow.yml").read_bytes() == (ROOT / "packaging/flow/flow.yml").read_bytes()


def test_the_pull_requests_that_move_a_branch_are_not_changes(tmp_path, capsys):
    pulls = [_pull(1, "hf-a", title="Fix A"), _pull(2, "develop", title="Release 0.9.1"), _pull(3, "main", title="Back")]
    # A fork's main brings its owner's changes: it stays.
    upstream = _pull(4, "main", head_repo="someone/TerrascopeBr", title="Upstream")
    assert [pull["number"] for pull in release_name.changes([*pulls, upstream])] == [1, 4]
    (tmp_path / "p.json").write_text(json.dumps(pulls), encoding="utf-8")
    (tmp_path / "r.json").write_text(json.dumps([{"name": "0.9 (x)", "tagName": "t"}]), encoding="utf-8")
    release_name.main(["name", "--releases", str(tmp_path / "r.json"), "--pulls", str(tmp_path / "p.json")])
    assert capsys.readouterr().out.strip() == "0.9.1 (Fix A)"      # still a patch: only hf-* changes
    release_name.main(["notes", "--pulls", str(tmp_path / "p.json"), "--version", "0.9.1"])
    notes = capsys.readouterr().out
    assert "Fix A" in notes and "Release 0.9.1" not in notes and "Back" not in notes


def test_the_release_pull_request_still_holds_its_milestone():
    release = dict(_pull(2, "develop"), milestone="0.9.1")
    milestones = [{"repo": REPO, "title": "0.9.1", "state": "open", "open": 1}]
    assert release_name.gate([release], milestones)["wait"] == [{"title": "0.9.1", "open": 1}]


def test_a_pull_request_does_not_share_the_queue_of_the_releases():
    workflow = yaml.safe_load((ROOT / ".github/workflows/build-windows.yml").read_text(encoding="utf-8"))
    assert "pull_request" in workflow["concurrency"]["group"] and "github.event.number" in workflow["concurrency"]["group"]


@pytest.fixture
def clone(tmp_path):
    """A clone whose origin has main and develop, both with one commit."""
    if not BASH or not shutil.which("git"):
        pytest.skip("needs bash and git")
    def git(*args, cwd):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=cwd, check=True,
                       capture_output=True)
    origin, work = tmp_path / "origin", tmp_path / "work"
    origin.mkdir()
    git("init", "-q", "-b", "main", cwd=origin)
    git("commit", "-q", "--allow-empty", "-m", "first", cwd=origin)
    git("branch", "develop", cwd=origin)
    git("clone", "-q", str(origin), str(work), cwd=tmp_path)
    return origin, work, git


def _check(work, head, head_repo=REPO):
    step = yaml.safe_load((ROOT / ".github/workflows/flow.yml").read_text(encoding="utf-8"))["jobs"]["flow"]["steps"][-1]
    return subprocess.run([BASH, "-c", step["run"]], cwd=work, capture_output=True, text=True,
                          env={**os.environ, "HEAD": head, "HEAD_REPO": head_repo, "REPO": REPO}).returncode


def test_main_takes_develop_and_hotfixes_of_the_repository_only(clone):
    _origin, work, _git = clone
    assert _check(work, "develop") == 0 and _check(work, "hf-urgent") == 0
    assert _check(work, "fb-topic") == 1 and _check(work, "develop", "someone/TerrascopeBr") == 1


def test_a_release_waits_for_the_hotfixes_of_main_in_develop(clone):
    origin, work, git = clone
    git("commit", "-q", "--allow-empty", "-m", "urgent", cwd=origin)
    git("fetch", "-q", cwd=work)
    assert _check(work, "develop") == 1
    git("checkout", "-q", "develop", cwd=origin)
    git("merge", "-q", "--no-ff", "-m", "main into develop", "main", cwd=origin)
    git("fetch", "-q", cwd=work)
    assert _check(work, "develop") == 0
