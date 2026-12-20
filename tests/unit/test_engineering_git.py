import subprocess
from pathlib import Path

import pytest

from local_ai import git_tools
from local_ai.events import Journal
from local_ai.project_discovery import discover
from local_ai.tools import GitOperation, WorkspaceTools, digest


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
    source.write_text("verified change")
    eligible = {source: digest(source.read_bytes())}
    assert discover(tmp_path, "Alpha", 2)["matches"][0]["build"] == ["pom.xml"]
    with pytest.raises(PermissionError):
        await git_tools.stage(root, tmp_path, ["prior.txt"], eligible)
    command(root, "add", "prior.txt")
    with pytest.raises(PermissionError):
        await git_tools.commit(root, tmp_path, ["current.txt"], eligible, "Scoped change")
    command(root, "restore", "--staged", "prior.txt")
    committed = await git_tools.commit(root, tmp_path, ["current.txt"], eligible, "Scoped change")
    assert committed["verified"]
    assert outside.read_text() == "user change"
    tools = WorkspaceTools(tmp_path, Journal(tmp_path / "state/db.sqlite"), "one", tmp_path / "state")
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
