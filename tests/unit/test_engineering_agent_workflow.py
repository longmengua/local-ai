"""Simulated inference with the real Agent, file tools, child process and Git remote."""
import asyncio
import json
import sys
from collections.abc import Iterator

import pytest

from local_ai.agent import Agent
from local_ai.providers import LocalProvider


class ToolScript(LocalProvider):
    steps: Iterator[tuple[str, dict]] = iter(())
    authorization: str | None = None

    async def turn(self, _model, messages, *, tools, structured, **kwargs):
        if structured:
            route = {"mode": "tools"}
            if self.authorization:
                route["push_authorization"] = self.authorization
            return {"role": "assistant", "content": json.dumps(route), "tool_calls": []}
        try:
            name, arguments = next(self.steps)
        except StopIteration:
            return {"role": "assistant", "content": "Fixture sequence finished", "tool_calls": []}
        if name == "replace_text":
            assert messages[-1]["tool_name"] == "read_file"
            arguments = {**arguments, "sha256": json.loads(messages[-1]["content"])["sha256"]}
        assert any(item["function"]["name"] == name for item in tools)
        return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": arguments}}]}


@pytest.mark.asyncio
async def test_agent_workspace_and_git_pipeline_without_eligibility_injection(tmp_path, monkeypatch):
    from tests.unit.test_engineering_git import command, git_identity

    root = tmp_path / "calculation-project"
    root.mkdir()
    command(root, "init", "--initial-branch=main")
    git_identity(root)
    command(tmp_path, "init", "--bare", "--initial-branch=main", "remote.git")
    command(root, "remote", "add", "origin", str(tmp_path / "remote.git"))
    target = root / "calculation.py"
    target.write_text("def calculate():\n    return 2\n")
    (root / "pyproject.toml").write_text("[project]\nname='calculation-fixture'\nversion='1.0.0'\n")
    (root / "check.py").write_text("from calculation import calculate\nassert calculate() == 3\n")
    command(root, "add", ".")
    command(root, "commit", "-m", "Baseline")
    command(root, "push", "origin", "main")
    previous = command(root, "rev-parse", "HEAD")
    provider = ToolScript(1)
    agent = Agent(tmp_path / ".runtime", tmp_path, provider)
    monkeypatch.setattr(agent.admission, "compatible", lambda _model: True)
    monkeypatch.setattr(agent.admission, "view", lambda _model: {"validated_thinking": []})
    monkeypatch.setattr(agent.admission, "schedule", lambda: None)
    session = agent.session("fixture")
    session.full = True
    parent = {"path": root.name}
    source = f"{root.name}/calculation.py"
    provider.steps = iter([
        ("find_project", {"path": ".", "name": "calculation-project"}),
        ("read_file", {"path": source}),
        ("replace_text", {"path": source, "old": "return 2", "new": "return 3"}),
        ("run_command", {"executable": sys.executable, "arguments": ["check.py"], "cwd": root.name}),
    ])
    assert agent.start(session, "edit", "fixture-inference", "Locate the calculation project, then fix and test it.", "High")
    assert session.active is not None
    await asyncio.wait_for(session.active, 30)
    records = agent.journal.since("edit", 0)
    assert records[-1]["type"] == "completed"
    findings = [item["result"] for item in records if item.get("tool") == "find_project" and "result" in item]
    assert findings[0]["matches"][0]["path"] == str(root)
    assert any(item.get("result", {}).get("exit_code") == 0 for item in records if item.get("tool") == "run_command")
    assert target.read_text() == "def calculate():\n    return 3\n"
    provider.steps = iter([
        ("git", {**parent, "action": "add", "paths": ["calculation.py"]}),
        ("git", {**parent, "action": "commit", "paths": ["calculation.py"], "message": "Fix calculation"}),
        ("git", {**parent, "action": "push", "branch": "main", "remote": "origin"}),
    ])
    provider.authorization = "Push to origin main"
    assert agent.start(session, "publish", "fixture-inference", "Stage and commit the change. Push to origin main.", "High")
    assert session.active is not None
    await asyncio.wait_for(session.active, 30)
    records = agent.journal.since("publish", 0)
    assert records[-1]["type"] == "completed"
    assert not any(event["type"] == "approval" for event in records)
    results = [event["result"] for event in records if event["type"] == "tool_result"]
    assert all(result["exit_code"] == 0 for result in results)
    head = command(root, "rev-parse", "HEAD")
    assert head != previous and results[1]["commit"] == head
    assert command(tmp_path / "remote.git", "rev-parse", "refs/heads/main") == head
