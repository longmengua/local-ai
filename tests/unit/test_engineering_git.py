import subprocess
from pathlib import Path

import pytest

from local_ai.events import Journal
from local_ai.project_discovery import discover
from local_ai.tools import (
    Create,
    GitOperation,
    PathArgs,
    Replace,
    Transfer,
    WorkspaceTools,
    digest,
)


def command(root, *args):
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, encoding="utf-8", errors="replace").stdout.strip()


def git_identity(root):
    command(root, "config", "user.name", "Local AI Fixture")
    command(root, "config", "user.email", "fixture@example.test")


@pytest.mark.asyncio
async def test_synthetic_git_remote_and_scoped_index(tmp_path):
    command(tmp_path, "init", "--bare", "--initial-branch=main", "remote.git")
    command(tmp_path, "init", "--initial-branch=main", "seed")
    seed = tmp_path / "seed"
    git_identity(seed)
    (seed / "pom.xml").write_text("<project />")
    (seed / "current.txt").write_text("original")
    (seed / "prior.txt").write_text("existing")
    command(seed, "add", ".")
    command(seed, "commit", "-m", "Initial")
    command(seed, "push", str(tmp_path / "remote.git"), "main")
    command(tmp_path, "clone", str(tmp_path / "remote.git"), "專案 Alpha")
    root = tmp_path / "專案 Alpha"
    git_identity(root)
    source, outside = root / "current.txt", root / "prior.txt"
    command(root, "remote", "rename", "origin", "fixture")
    command(tmp_path, "clone", str(tmp_path / "remote.git"), "second")
    outside.write_text("user change")
    journal = Journal(tmp_path / "state/db.sqlite")
    tools = WorkspaceTools(tmp_path, journal, "one", tmp_path / "state")
    change = Replace(path=f"{root.name}/current.txt", sha256=digest(source.read_bytes()),
                     old="original", new="verified change")
    assert (await tools.replace(change, False))["verified"]
    assert discover(tmp_path, "Alpha", 2)["matches"][0]["build"] == ["pom.xml"]
    with pytest.raises(PermissionError):
        await tools.run_git(GitOperation(path=root.name, action="add", paths=["prior.txt"]), False)
    command(root, "add", "prior.txt")
    commit = GitOperation(path=root.name, action="commit", paths=["current.txt"], message="Scoped change")
    with pytest.raises(PermissionError):
        await tools.run_git(commit, False)
    command(root, "restore", "--staged", "prior.txt")
    assert (await tools.run_git(GitOperation(path=root.name, action="add", paths=["current.txt"]), False))["verified"]
    tools.bind("commit the verified work")
    tools = WorkspaceTools(tmp_path, journal, "one", tmp_path / "state")
    committed = await tools.run_git(commit, False)
    assert committed["verified"]
    assert outside.read_text() == "user change"
    action = GitOperation(path=root.name, action="push", remote="fixture", branch="main")
    with pytest.raises(PermissionError, match="explicitly authorize"):
        await tools.run_git(action, False)
    tools.git_push = True
    result = await tools.run_git(action, False)
    assert result["verified"]
    assert command(tmp_path / "remote.git", "rev-parse", "refs/heads/main") == committed["commit"]
    pulled = await tools.run_git(GitOperation(path="second", action="pull", branch="main"), False)
    assert pulled["verified"]
    assert (tmp_path / "second/current.txt").read_text() == source.read_text()
    assert (tmp_path / "second/prior.txt").read_text() != outside.read_text()
    assert Path(result["cwd"]) == root

    second = tmp_path / "second"
    branch = GitOperation(path="second", action="branch", branch="review")
    assert (await tools.run_git(branch, False))["verified"]
    assert command(second, "rev-parse", "review") == committed["commit"]
    switch = GitOperation(path="second", action="switch", branch="review")
    (second / "current.txt").write_text("unstaged user change")
    with pytest.raises(PermissionError, match="Switching branches was refused"):
        await tools.run_git(switch, False)
    with pytest.raises(PermissionError, match="Pull was refused"):
        await tools.run_git(GitOperation(path="second", action="pull", branch="main"), False)
    assert (second / "current.txt").read_text() == "unstaged user change"
    command(second, "restore", "current.txt")
    assert (await tools.run_git(switch, False))["verified"]
    git_identity(second)
    (second / "current.txt").write_text("diverged change")
    command(second, "add", "current.txt")
    command(second, "commit", "-m", "Diverged local work")
    divergent_head = command(second, "rev-parse", "HEAD")

    command(seed, "pull", "--ff-only", str(tmp_path / "remote.git"), "main")
    (seed / "current.txt").write_text("another remote change")
    command(seed, "add", "current.txt")
    command(seed, "commit", "-m", "Diverged remote work")
    command(seed, "push", str(tmp_path / "remote.git"), "main")
    conflict = await tools.run_git(GitOperation(path="second", action="pull", branch="main"), False)
    assert not conflict["verified"] and conflict["exit_code"] != 0
    assert command(second, "rev-parse", "HEAD") == divergent_head
    assert command(second, "status", "--porcelain") == ""


@pytest.mark.asyncio
async def test_git_tracks_creation_deletion_restore_copy_and_move(tmp_path):
    command(tmp_path, "init", "--initial-branch=main")
    git_identity(tmp_path)
    for filename in ("tracked.txt", "source.txt"):
        (tmp_path / filename).write_text("original")
    command(tmp_path, "add", ".")
    command(tmp_path, "commit", "-m", "Initial")
    state = tmp_path / ".runtime"
    tools = WorkspaceTools(tmp_path, Journal(state / "db.sqlite"), "first", state)
    git_action = lambda action, files: GitOperation(path=".", action=action, paths=files, message="Scope change")
    assert (await tools.create(Create(path="new.txt", text="created"), False))["verified"]
    assert (await tools.remove(PathArgs(path="tracked.txt"), False))["verified"]
    assert (await tools.run_git(git_action("add", ["new.txt", "tracked.txt"]), False))["verified"]
    assert (await tools.restore(PathArgs(path="tracked.txt"), False))["verified"]
    assert (await tools.restore(PathArgs(path="new.txt"), False))["verified"]
    assert (await tools.run_git(git_action("add", ["new.txt", "tracked.txt"]), False))["verified"]
    assert command(tmp_path, "diff", "--cached", "--name-only") == ""
    assert (await tools.copy(Transfer(path="source.txt", destination="copy.txt"), False))["verified"]
    assert (await tools.move(Transfer(path="source.txt", destination="moved.txt"), False))["verified"]
    result = await tools.run_git(git_action("commit", ["source.txt", "copy.txt", "moved.txt"]), False)
    assert result["verified"] and result["paths"] == ["copy.txt", "moved.txt", "source.txt"]


@pytest.mark.asyncio
async def test_git_enforces_existing_hooks_and_signing(tmp_path):
    command(tmp_path, "init", "--initial-branch=main")
    git_identity(tmp_path)
    (tmp_path / "initial.txt").write_text("baseline")
    command(tmp_path, "add", ".")
    command(tmp_path, "commit", "-m", "Initial")
    baseline = command(tmp_path, "rev-parse", "HEAD")
    hooks = tmp_path / ".git/hooks"
    (hooks / "pre-commit").write_bytes(b"#!/bin/sh\nprintf blocked > .git/hook-observed\nexit 7\n")
    (hooks / "pre-commit").chmod(0o755)
    state = tmp_path / ".runtime"
    tools = WorkspaceTools(tmp_path, Journal(state / "db.sqlite"), "first", state)
    assert (await tools.create(Create(path="change.txt", text="work"), False))["verified"]
    request = GitOperation(path=".", action="commit", paths=["change.txt"], message="Check repository policy")
    denied = await tools.run_git(request, False)
    assert not denied["verified"] and command(tmp_path, "rev-parse", "HEAD") == baseline
    assert (tmp_path / ".git/hook-observed").read_text() == "blocked"
    (hooks / "pre-commit").write_bytes(b"#!/bin/sh\nexit 0\n")
    command(tmp_path, "config", "commit.gpgSign", "true")
    command(tmp_path, "config", "gpg.program", str(tmp_path / "unavailable-signing-fixture"))
    denied = await tools.run_git(request, False)
    assert not denied["verified"] and command(tmp_path, "rev-parse", "HEAD") == baseline
    assert "sign" in denied["stderr"].lower()
