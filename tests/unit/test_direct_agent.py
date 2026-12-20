import asyncio
import sys

import pytest

from local_ai.agent import Agent
from local_ai.events import Journal
from local_ai.permissions import local_path
from local_ai.providers import LocalProvider, thinking_option
from local_ai.tools import Command, Patch, PathArgs, Read, WorkspaceTools, digest


@pytest.mark.parametrize(("encoding", "eol"), [("utf-8-sig", "\r\n"), ("utf-16", "\r\n"), ("utf-8", "\n"), ("cp950", "\r\n")])
async def test_patch_and_two_undo_steps_preserve_bytes(tmp_path, encoding, eol):
    root = tmp_path / "專案 空格"
    root.mkdir()
    state = tmp_path / "state"
    tools = WorkspaceTools(root, Journal(state / "db.sqlite3"), "one", state)
    path = root / "標記.txt"
    original = f"第一行{eol}  中文{eol}最後".encode(encoding)
    path.write_bytes(original)
    for old, new in [("  中文", "  修正"), ("  修正", "  最終")]:
        before = path.read_bytes()
        result = await tools.patch(Patch.model_validate({"path": path.name, "sha256": digest(before),
            "encoding": "cp950" if encoding == "cp950" else None,
            "hunks": [{"start_line": 2, "old_lines": [old], "new_lines": [new]}]}), False)
        assert result["verified"]
        previous = before
    assert (await tools.restore(PathArgs(path=path.name), False))["verified"]
    assert path.read_bytes() == previous
    assert (await tools.restore(PathArgs(path=path.name), False))["verified"]
    assert path.read_bytes() == original


async def test_stale_edits_and_undo_leave_user_changes_intact(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    state = tmp_path / "state"
    tools = WorkspaceTools(root, Journal(state / "db.sqlite3"), "one", state)
    path = root / "data.txt"
    path.write_bytes(b"first\r\nsecond\nthird")
    before = await tools.read(Read(path=path.name), False)
    args = Patch.model_validate({"path": path.name, "sha256": before["sha256"],
                                 "hunks": [{"start_line": 2, "old_lines": ["second"], "new_lines": ["changed"]}]})
    assert (await tools.patch(args, False))["verified"]
    assert path.read_bytes() == b"first\r\nchanged\nthird"
    with pytest.raises(ValueError, match="Stale"):
        await tools.patch(args, False)
    path.write_bytes(b"user change")
    with pytest.raises(ValueError, match="overwrite"):
        await tools.restore(PathArgs(path=path.name), False)
    assert path.read_bytes() == b"user change"


@pytest.mark.parametrize("name", ["../outside", "C:relative", "file.txt:stream", "\\\\server\\share\\f", "CON"])
def test_invalid_workspace_paths(tmp_path, name):
    with pytest.raises(PermissionError):
        local_path(tmp_path, name)


def test_duplicate_tool_receipt_stays_blocked_after_reopen(tmp_path):
    path = tmp_path / "journal.sqlite3"
    journal = Journal(path)
    assert journal.begin("task", "call")[0]
    assert not Journal(path).begin("task", "call")[0]
    journal.finish("task", "call", {"ok": True, "sha256": "receipt"})
    assert Journal(path).begin("task", "call") == (False, {"ok": True, "sha256": "receipt"})


@pytest.mark.parametrize(("metadata", "strategy", "expected"), [
    ({}, "High", None), ({"thinking": {"values": [True, False]}}, "Instant", False),
    ({"thinking": {"values": ["low", "medium", "high"]}}, "Extra High", "high"),
    ({"thinking": {"values": ["low", "high"]}}, "Medium", None),
])
def test_native_thinking_never_sends_an_unadvertised_value(metadata, strategy, expected):
    assert thinking_option(metadata, strategy) == expected


async def test_real_process_result_and_token_isolation(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    state = tmp_path / "state"
    tools = WorkspaceTools(root, Journal(state / "db.sqlite3"), "one", state)
    monkeypatch.setenv("LOCAL_AI_DESKTOP_HOST", "private")
    command = Command(executable=sys.executable, arguments=["-c",
        "import os,sys; print('LOCAL_AI_DESKTOP_HOST' in os.environ); print('err',file=sys.stderr); sys.exit(7)"])
    result = await tools.run(command, False)
    assert result["exit_code"] == 7 and result["stdout"].strip() == "False" and result["stderr"].strip() == "err"


async def test_deny_prevents_command_and_cancellation_stops_owned_process(tmp_path):
    workspace = tmp_path / "repo"
    workspace.mkdir()
    agent = Agent(tmp_path / "state", workspace, LocalProvider(11434))
    session = agent.session("a")
    tool = session.tools.registry["run_command"]
    run = asyncio.create_task(agent.execute(session, "task", "1", tool, {"executable": sys.executable,
        "arguments": ["-c", "from pathlib import Path; Path('denied').touch()"]}, lambda *_a, **_k: None))
    await asyncio.sleep(0)
    agent.approvals["task", "1"].set_result(False)
    assert (await run)["denied"] and not (workspace / "denied").exists()
    launched = await session.tools.start(Command(executable=sys.executable, arguments=["-c", "import time; time.sleep(60)"]), False)
    assert launched["verified"]
    await agent.cancel(session)
    assert session.tools.processes[launched["process_id"]][0].returncode is not None


async def test_patch_and_restore_use_the_exact_target_supplied_by_the_user(tmp_path):
    from local_ai.tools import Hunk, Patch, PathArgs, WorkspaceTools, digest

    folder = tmp_path / "設計 資料"
    folder.mkdir()
    path = folder / "工作 筆記.txt"
    before = "開頭\r\n原文\r\n保留\r\n".encode()
    path.write_bytes(before)
    state = tmp_path / ".journal"
    tools = WorkspaceTools(tmp_path, Journal(state / "agent.sqlite3"), "edit", state)
    tools.bind('修改「設計 資料/工作 筆記.txt」，保留其他行。')
    wrong = "設計 資料/工作 答記.txt"
    patch = Patch(path=wrong, sha256=digest(before), hunks=[Hunk(start_line=2, old_lines=["原文"], new_lines=["更新"])])
    assert (await tools.patch(patch, False))["verified"]
    assert path.read_bytes() == before.replace("原文".encode(), "更新".encode())
    assert not (tmp_path / wrong).exists()
    assert (await tools.restore(PathArgs(path=wrong), False))["restored_sha256"] == digest(before)
    assert path.read_bytes() == before
