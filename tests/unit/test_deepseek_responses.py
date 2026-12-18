import json

import pytest

from scripts.windows.deepseek_responses import (
    available_tools,
    disposition,
    function_schema,
    output_item,
    recorded_report,
    stream_events,
    turn_work,
)


def test_workspace_command_keeps_codex_default_permissions():
    schema = function_schema({
        "name": "exec_command",
        "parameters": {"type": "object", "required": ["cmd"], "properties": {
            "cmd": {"type": "string"},
            "sandbox_permissions": {"type": "string"},
            "justification": {"type": "string"},
            "prefix_rule": {"type": "array"},
        }},
    })
    tools = {"exec_command": schema}
    decision = {"name": "exec_command", "arguments": {"cmd": "Get-Content note.txt"}}
    call = output_item(decision, tools, set())
    assert json.loads(call["arguments"]) == decision["arguments"]
    assert "response.output_item.done" in "".join(stream_events({"output": [call]}))
    decision["arguments"]["sandbox_permissions"] = "require_escalated"
    with pytest.raises(ValueError, match="Unexpected tool arguments"):
        output_item(decision, tools, set())


def test_answer_containing_tool_json_is_not_a_tool_call():
    answer = '{"name":"exec_command","arguments":{"cmd":"Get-Content note.txt"}}'
    item = output_item({"answer": answer}, {}, set())
    assert item["type"] == "message"
    assert item["content"][0]["text"] == answer
    with pytest.raises(ValueError, match="Unknown tool"):
        output_item({"name": "exec_command", "arguments": {}}, {}, set())


def test_work_review_requires_native_results_from_this_turn():
    payload = {"input": [
        {"role": "user", "content": "Previous task"},
        {"type": "function_call", "name": "exec_command", "call_id": "old", "arguments": "{}"},
        {"type": "function_call_output", "call_id": "old", "output": "old result"},
        {"role": "user", "content": "Check this workspace"},
        {"role": "assistant", "content": "I already checked."},
        {"type": "function_call", "name": "exec_command", "call_id": "new", "arguments": "{}"},
        {"type": "function_call_output", "call_id": "unmatched", "output": "not a result for this call"},
    ]}
    review = {"state": "verified", "evidence": [0]}
    assert turn_work(payload) == ("Check this workspace", [])
    assert disposition(review, []) == "action"
    payload["input"].append({"type": "function_call_output", "call_id": "new", "output": "actual result"})
    request, evidence = turn_work(payload)
    assert request == "Check this workspace"
    assert evidence == [{"index": 0, "tool": "exec_command", "arguments": "{}", "result": "actual result"}]
    assert disposition(review, evidence) == "verified"
    assert disposition({**review, "next_action": "Run the remaining check"}, evidence) == "action"
    assert disposition({**review, "state": "blocked"}, evidence) == "action"


def test_final_response_can_preserve_actual_results_when_the_model_stalls():
    evidence = [{"tool": "exec_command", "arguments": '{"cmd":"python -m unittest"}',
                 "exit_code": 0, "result": "Ran 1 test\nOK"}]
    item = output_item(recorded_report(evidence, "Stopped"), {}, set())
    text = item["content"][0]["text"]
    assert item["type"] == "message"
    assert "退出碼 0" in text
    assert "Ran 1 test" in text and "OK" in text


def test_tool_catalog_tracks_model_capability_and_live_codex_processes():
    stdin = {"type": "function", "name": "write_stdin", "parameters": {
        "type": "object", "properties": {"session_id": {"type": "integer"}, "chars": {"type": "string"}},
        "required": ["session_id", "chars"], "additionalProperties": False,
    }}
    shell = {"type": "function", "name": "exec_command"}
    payload = {"tools": [shell, stdin, {"type": "function", "name": "view_image"}], "input": []}
    assert available_tools(payload) == [shell]
    envelope = "Chunk ID: 52ac\r\nWall time: 0.1 seconds\r\n"
    payload["input"].extend([
        {"type": "function_call", "name": "exec_command", "call_id": "fake"},
        {"type": "function_call_output", "call_id": "fake",
         "output": envelope + "Process exited with code 0\nOutput:\nProcess running with session ID 99"},
        {"type": "function_call_output", "call_id": "unmatched",
         "output": envelope + "Process running with session ID 98"},
    ])
    assert available_tools(payload) == [shell]
    payload["input"].extend([
        {"type": "function_call", "name": "exec_command", "call_id": "start"},
        {"type": "function_call_output", "call_id": "start",
         "output": envelope + "Process running with session ID 37\nOutput:\nstarting"},
    ])
    stdin_schema = available_tools(payload)[1]["parameters"]
    assert stdin_schema["properties"]["session_id"]["enum"] == [37]
    assert "enum" not in stdin["parameters"]["properties"]["session_id"]
    with pytest.raises(ValueError, match="Unknown Codex process session"):
        output_item({"name": "write_stdin", "arguments": {"session_id": 99, "chars": ""}},
                    {"write_stdin": stdin_schema}, set())
    payload["input"].extend([
        {"type": "function_call", "name": "write_stdin", "call_id": "finish", "arguments": '{"session_id":37}'},
        {"type": "function_call_output", "call_id": "finish", "output": envelope + "Process exited with code 0"},
    ])
    assert available_tools(payload) == [shell]
