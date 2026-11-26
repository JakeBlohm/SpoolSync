from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from spoolsync.updater import Updater


def git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True,
                   capture_output=True)


@pytest.fixture
def repos(tmp_path):
    """A bare 'GitHub' repo and a clone standing in for /opt/spoolsync (local paths only)."""
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "overnight-main", str(remote)], check=True)
    seed = tmp_path / "seed"
    subprocess.run(["git", "init", "-q", "-b", "overnight-main", str(seed)], check=True)
    (seed / "requirements.txt").write_text("")
    (seed / "app.txt").write_text("v1\n")
    git(seed, "add", "-A")
    git(seed, "commit", "-qm", "v1")
    git(seed, "remote", "add", "origin", str(remote))
    git(seed, "push", "-q", "origin", "overnight-main")
    clone = tmp_path / "opt-spoolsync"
    subprocess.run(["git", "clone", "-q", "-b", "overnight-main", str(remote), str(clone)], check=True)
    return seed, clone


def push_change(seed, text, msg):
    (seed / "app.txt").write_text(text)
    git(seed, "commit", "-qam", msg)
    git(seed, "push", "-q", "origin", "overnight-main")


def make(clone):
    restarts = []
    u = Updater(root=clone, restart=lambda: restarts.append(1))
    u._pip = lambda: (True, "")
    return u, restarts


def test_version_and_nothing_new(repos):
    _, clone = repos
    u, _ = make(clone)
    v = u.version()
    assert v["enabled"] and v["branch"] == "overnight-main" and v["current"]["subject"] == "v1"
    c = u.check()
    assert c["ok"] and c["available"] == 0
    assert u.update()["message"] == "already up to date"


def test_update_fast_forwards_and_restarts(repos):
    seed, clone = repos
    push_change(seed, "v2\n", "Milestone 53: something new")
    u, restarts = make(clone)
    c = u.check()
    assert c["available"] == 1 and c["commits"][0]["subject"] == "Milestone 53: something new"
    r = u.update()
    assert r["ok"] and r["updated_to"]["subject"] == "Milestone 53: something new"
    assert (clone / "app.txt").read_text() == "v2\n"
    assert restarts == [1]
    assert u.version()["previous"]["subject"] == "v1"


def test_rollback_returns_to_previous_once(repos):
    seed, clone = repos
    push_change(seed, "v2\n", "v2")
    u, restarts = make(clone)
    u.update()
    r = u.rollback()
    assert r["ok"] and (clone / "app.txt").read_text() == "v1\n"
    assert u.rollback()["message"] == "nothing to roll back to"
    assert u.check()["available"] == 1   # the newer version is offered again


def test_refuses_when_changed_by_hand(repos):
    seed, clone = repos
    push_change(seed, "v2\n", "v2")
    (clone / "app.txt").write_text("hand edit\n")
    u, restarts = make(clone)
    c = u.check()
    assert c["can_update"] is False and "by hand" in c["message"]
    assert u.update()["ok"] is False and restarts == []


def test_unreachable_remote(repos, tmp_path):
    _, clone = repos
    git(clone, "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    u, _ = make(clone)
    c = u.check()
    assert c["ok"] is False and "couldn't reach GitHub" in c["message"]


def test_not_a_git_copy(tmp_path):
    u = Updater(root=tmp_path)
    assert u.version() == {"enabled": False, "reason": "not running from a git copy"}


def test_routes_off_for_fake_adapter(client):
    assert client.get("/api/system/version").json()["enabled"] is False
    assert client.post("/api/system/update").status_code == 404


def test_follows_branch_renamed_on_github(repos):
    """overnight-main renamed to main on GitHub: the update check switches the clone over."""
    seed, clone = repos
    remote = seed / ".." / "remote.git"
    git(remote, "branch", "-m", "overnight-main", "main")
    git(remote, "symbolic-ref", "HEAD", "refs/heads/main")
    git(seed, "branch", "-m", "overnight-main", "main")
    (seed / "app.txt").write_text("v2\n")
    git(seed, "commit", "-qam", "after rename")
    git(seed, "push", "-q", "origin", "main")
    u, restarts = make(clone)
    c = u.check()
    assert c["ok"] and c["available"] == 1, c
    assert u.branch() == "main"
    assert u.update()["ok"] and (clone / "app.txt").read_text() == "v2\n"


def test_does_not_follow_unrelated_default_branch(repos):
    seed, clone = repos
    remote = seed / ".." / "remote.git"
    other = seed / ".." / "other"
    subprocess.run(["git", "init", "-q", "-b", "main", str(other)], check=True)
    (other / "x.txt").write_text("x")
    git(other, "add", "-A")
    git(other, "commit", "-qm", "unrelated")
    git(other, "push", "-q", str(remote), "main")
    git(remote, "symbolic-ref", "HEAD", "refs/heads/main")
    git(remote, "branch", "-D", "overnight-main")
    u, _ = make(clone)
    c = u.check()
    assert not c["ok"] and u.branch() == "overnight-main"
