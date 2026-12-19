import hashlib
import json
import shutil
import subprocess
from time import monotonic

import httpx
import pytest

from scripts.windows import deepseek_responses as adapter
from scripts.windows import desktop_workflow
from scripts.windows.desktop_workflow import (
    SHELL_WAIT_SECONDS,
    TEST_TIMEOUT_MARKER,
    FileSnapshot,
    Workflow,
    direct_workspace_plan,
    explicit_workspace_plan,
    inspect_command,
    read_snapshots,
    source_issues,
    turn_key,
    workspace_path,
)


def snapshot_output(files):
    return "\n".join("LocalAI file snapshot: " + json.dumps({
        "path": path, "hash": hashlib.sha256(content.encode()).hexdigest().upper(), "bom": False, "text": content,
    }) for path, content in files.items())


def test_workflow_repairs_failing_verification_and_requires_a_successful_rerun():
    work = Workflow.from_plan({
        "kind": "workspace_change",
        "files": [{"path": "spec.txt", "access": "read"}, {"path": "source.txt", "access": "edit"}],
        "test_command": "run project checks",
    })
    assert work is not None
    seen = []

    def finish(phase, code, detail="", output="real tool output"):
        assert work.phase == phase
        call_id = str(len(seen))
        work.attempts[call_id] = (phase, detail)
        seen.append({"call_id": call_id, "exit_code": code, "result": output})
        work.observe(seen)

    work.observe([{"call_id": "foreign", "exit_code": 0, "result": "all passed"}])
    finish("inspect", 0, output=snapshot_output({"spec.txt": "spec", "source.txt": "old\n"}))
    finish("baseline", 1)
    finish("edit", 0, "source.txt")
    finish("verify", 1)
    assert "尚未驗證完成" in work.report()["answer"]
    proposed = {"path": "source.txt", "start_line": 2, "end_line": 2, "replacement": "correct"}
    with pytest.raises(ValueError, match="current file snapshot"):
        work.edit_command(proposed)
    finish("reread", 0, output=snapshot_output({"source.txt": "inserted\nwrong\n"}))
    command, path = work.edit_command(proposed)
    assert path == "source.txt"
    assert FileSnapshot.read({"text": "inserted\nwrong\n", "bom": False,
                              "hash": hashlib.sha256(b"inserted\nwrong\n").hexdigest().upper()}).digest in command
    finish("edit", 0, "source.txt")
    finish("verify", 0, output="checks passed")
    assert work.phase == "audit"
    finish("audit", 0, output=snapshot_output({"source.txt": "inserted\ncorrect\n", "spec.txt": "spec"}))
    assert work.phase == "done"
    assert "最後一次退出碼：0" in work.report()["answer"]
    assert "checks passed" in work.report()["answer"]
    assert "+correct" in work.report()["answer"]


@pytest.mark.skipif(shutil.which("pwsh") is None, reason="Requires PowerShell 7")
def test_native_snapshot_edit_rejects_stale_bytes_and_preserves_utf8_bom_and_crlf(tmp_path):
    path = tmp_path / "app.txt"
    original = "α\r\nold\r\n👋\nlast".encode("utf-8-sig")
    path.write_bytes(original)

    def run(command):
        return subprocess.run(["pwsh", "-NoProfile", "-Command", command], cwd=tmp_path,
                              capture_output=True, encoding="utf-8", check=False)

    read = run(inspect_command([path.name]))
    assert read.returncode == 0, read.stderr
    snapshot = read_snapshots(read.stdout, [path.name])[path.name]
    before, selected, replacement, _ = snapshot.replacement(2, 2, "new\nextra")
    command = snapshot.edit_command(path.name, before, selected, replacement)
    path.write_bytes(original + b" concurrent")
    assert run(command).returncode != 0
    assert path.read_bytes() == original + b" concurrent"
    path.write_bytes(original)
    result = run(command)
    assert result.returncode == 0, result.stderr
    assert path.read_bytes() == original.replace(b"old", b"new\r\nextra")


def test_turn_key_ignores_tool_results_but_changes_for_a_new_user_turn():
    request = {
        "prompt_cache_key": "test-chat",
        "input": [{"type": "message", "role": "user", "content": "Change source and verify"}],
    }
    first = turn_key(request)
    request["input"].append({"type": "function_call_output", "call_id": "1", "output": "done"})
    assert turn_key(request) == first
    request["input"].append({"type": "message", "role": "user", "content": "Change source and verify"})
    assert turn_key(request) != first


@pytest.mark.parametrize("path", [r"..\outside", r"C:\outside", r"\\server\share\file", "stream:file"])
def test_workspace_path_rejects_external_paths(path):
    with pytest.raises(ValueError, match="relative workspace path"):
        workspace_path(path)


@pytest.mark.parametrize("request_text", [
    "請讀取 SPEC.md 與 convert.py，依規格只修正 convert.py，實際執行 python -m unittest，再回報。",
    "先看 SPEC.md，把這項需求實作；改 `convert.py` 之後跑測試。",
    "看完 SPEC.md 後，把 `convert.py` 修好並驗證。",
    "Read SPEC.md and patch convert.py. Verify with python -m unittest.",
])
def test_explicit_edit_can_recover_a_general_plan(request_text):
    model_plan = {"kind": "general", "files": [], "test_command": ""}
    workflow = Workflow.from_plan(explicit_workspace_plan(request_text, model_plan))
    assert workflow is not None
    assert workflow.paths == ("SPEC.md", "convert.py")
    assert workflow.editable == ("convert.py",)


@pytest.mark.parametrize("request_text", [
    "請讀取 SPEC.md，不要修改 convert.py，跑一下測試。",
    "如何修改 convert.py 和跑測試？",
    "Read and test convert.py but never edit convert.py.",
])
def test_read_only_and_advice_do_not_override_a_general_plan(request_text):
    model_plan = {"kind": "general", "files": [], "test_command": ""}
    assert explicit_workspace_plan(request_text, model_plan) is model_plan


def test_duplicate_detection_respects_python_scopes_and_property_setters():
    original = """def run():
    return 1

class Job:
    @property
    def run(self):
        return 2
    @run.setter
    def run(self, value):
        pass
"""
    assert source_issues("workflow.py", original, original) == []
    duplicate = original + "\nasync def run():\n    return 3\n"
    assert "duplicate function run" in source_issues("workflow.py", original, duplicate)[0]


def test_audit_rejects_unexpected_file_changes_even_after_tests_pass():
    work = Workflow(("app.py", "spec.md"), ("app.py",), "run tests")
    work.original = read_snapshots(snapshot_output({"app.py": "pass\n", "spec.md": "rules\n"}), work.paths)
    after = read_snapshots(snapshot_output({"app.py": "x = 2\n", "spec.md": "modified\n"}), work.paths)
    work.expected["app.py"] = after["app.py"].digest
    work.audit(after)
    assert work.phase == "incomplete"
    assert "spec.md" in work.audit_errors[0]


def test_preflight_and_final_audit_both_reject_added_duplicate_functions():
    work = Workflow(("app.py",), ("app.py",), "test")
    initial = "def run():\n    return 1\n"
    work.original = read_snapshots(snapshot_output({"app.py": initial}), work.paths)
    work.snapshots = dict(work.original)
    duplicate = initial + "\ndef run():\n    return 2\n"
    with pytest.raises(ValueError, match="duplicate function run"):
        work.edit_command({"path": "app.py", "start_line": 1, "end_line": 2, "replacement": duplicate})
    after = read_snapshots(snapshot_output({"app.py": duplicate}), work.paths)
    work.expected["app.py"] = after["app.py"].digest
    work.audit(after)
    assert work.phase == "incomplete"
    assert "duplicate function run" in work.report()["answer"]


@pytest.mark.asyncio
async def test_model_timeout_checks_ollama_and_retries_with_fresh_decode():
    requests = []

    def respond(request):
        requests.append(request)
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": "test"})
        if len(requests) == 1:
            raise httpx.ReadTimeout("injected timeout", request=request)
        return httpx.Response(200, json={"message": {"content": '{"answer":"finished"}'}})

    budget = adapter.ModelBudget()
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond), base_url="http://localhost") as client:
        answer, _, _ = await adapter.generate(client, {"options": {"temperature": 0}}, budget)
    assert answer == {"answer": "finished"}
    assert [request.url.path for request in requests] == ["/api/chat", "/api/version", "/api/chat"]
    assert "逾時" in budget.incidents[0] and "有回應" in budget.incidents[0]
    assert json.loads(requests[-1].content)["options"]["repeat_penalty"] > 1


@pytest.mark.asyncio
async def test_model_timeouts_exhaust_budget_without_replaying_tools():
    requests = []

    def respond(request):
        requests.append(request.url.path)
        if request.url.path == "/api/version":
            return httpx.Response(503)
        raise httpx.ReadTimeout("injected timeout", request=request)

    budget = adapter.ModelBudget()
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond), base_url="http://localhost") as client:
        with pytest.raises(adapter.ModelUnavailable, match="上限"):
            await adapter.generate(client, {"options": {}}, budget)
    assert requests == ["/api/chat", "/api/version"] * adapter.MODEL_MAX_ATTEMPTS
    assert all("健康檢查無回應" in event for event in budget.incidents)


@pytest.mark.asyncio
async def test_truncated_edit_switches_to_json_and_keeps_edit_fields_validated():
    bodies = []

    def respond(request):
        if request.url.path == "/api/version":
            return httpx.Response(200, json={})
        body = json.loads(request.content)
        bodies.append(body)
        if len(bodies) == 1:
            return httpx.Response(200, json={"done_reason": "length", "message": {"content": ""}})
        proposed = {"path": "sample.py", "start_line": 1, "end_line": 1, "replacement": "pass"}
        if len(bodies) == 2:
            proposed["cwd"] = "another workspace"
        return httpx.Response(200, json={"message": {"content": json.dumps(proposed)}})

    budget = adapter.ModelBudget()
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond), base_url="http://localhost") as client:
        decision, _, _ = await adapter.json_plan(client, {"options": {}}, budget, adapter.EDIT_FORMAT, "Edit", {})
    assert decision == {"path": "sample.py", "start_line": 1, "end_line": 1, "replacement": "pass"}
    assert [request["format"] for request in bodies] == [adapter.EDIT_FORMAT, "json", "json"]
    assert bodies[1]["options"]["num_predict"] > bodies[0]["options"]["num_predict"]
    assert "輸出額度" in budget.incidents[0]


@pytest.mark.asyncio
async def test_tool_timeout_interrupts_once_and_reports_no_unverified_exit_code():
    work = Workflow(("app.py",), ("app.py",), "test", phase="verify")
    work.session = 77
    work.session_started = monotonic() - SHELL_WAIT_SECONDS - 1
    decision, attempt, _, _ = await adapter.workflow_step(
        None, {}, adapter.ModelBudget(), work, "test", [], {"write_stdin": {}},
    )
    assert decision["arguments"] == {"session_id": 77, "chars": "\x03", "yield_time_ms": 1000}
    assert attempt is not None
    work.attempts["cancel"] = attempt
    work.observe([{"call_id": "cancel", "result": "stdin is closed"}])
    assert work.phase == "incomplete" and work.session is None
    assert "未能確認工具已停止" in work.report()["answer"]


@pytest.mark.skipif(shutil.which("pwsh") is None, reason="Requires PowerShell 7")
def test_native_test_deadline_returns_timeout_and_preserves_explicit_exit_code(monkeypatch):
    monkeypatch.setattr(desktop_workflow, "TEST_WAIT_SECONDS", 2)
    for command, code in [("exit 17", 17), ("Start-Sleep -Seconds 300", 124)]:
        invocation = desktop_workflow.test_command_with_deadline(command)
        result = subprocess.run(["pwsh", "-NoProfile", "-Command", invocation], check=False, timeout=10,
                                capture_output=True, encoding="utf-8")
        assert result.returncode == code, result.stderr
        assert (TEST_TIMEOUT_MARKER in result.stdout) == (code == 124)


@pytest.mark.parametrize("text, command", [
    ("先看 NOTES.md，把 alpha.py 修好，再執行 python -m unittest -v；最後回報。", "python -m unittest -v"),
    ("Read NOTES.md, patch alpha.py, verify by running npm test, then show the diff.", "npm test"),
])
def test_direct_test_invocation_does_not_need_model_classification(text, command):
    work = direct_workspace_plan(text)
    assert work is not None
    assert work.editable == ("alpha.py",)
    assert work.test_command == command


def test_direct_plan_falls_back_for_ambiguous_or_negated_commands():
    assert direct_workspace_plan("Patch alpha.py, do not run npm test.") is None
    assert direct_workspace_plan("Patch alpha.py and run npm test; run pytest -q.") is None


def test_complete_source_edit_checks_the_original_public_definition():
    work = Workflow(("alpha.py",), ("alpha.py",), "run tests")
    original = "def value(x):\n    return x\n\ndef label(x):\n    return str(x)\n"
    work.original = read_snapshots(snapshot_output({"alpha.py": original}), work.paths)
    work.snapshots = dict(work.original)
    assert work.can_edit_complete_source()
    with pytest.raises(ValueError, match="signatures and definitions: label"):
        work.edit_command({"path": "alpha.py", "source": "def value(x):\n    return x + 2\n"})
    with pytest.raises(ValueError, match="duplicate function label"):
        work.edit_command({"path": "alpha.py", "source": original + "\ndef label(x):\n    return str(x + 2)\n"})
    command, path = work.edit_command({"path": "alpha.py", "source": original.replace("return x", "return x + 2")})
    assert path == "alpha.py" and work.original[path].digest in command


def test_failure_reduction_keeps_expectations_before_long_output():
    output = "FAIL: test_text\nself.assertEqual(label(2), 'offset: 5')\nAssertionError: '5' != 'offset: 5'\n"
    output += "unrelated output\n" * 400
    diagnostics = desktop_workflow.test_diagnostics(output)
    assert "self.assertEqual(label(2), 'offset: 5')" in diagnostics
    assert "AssertionError: '5' != 'offset: 5'" in diagnostics
