import asyncio
import json

import httpx
import pytest

from scripts.windows import agent_tool_adapter as adapter


@pytest.mark.parametrize("stream", [False, True])
async def test_ollama_timeout_finishes_and_next_request_works(monkeypatch, stream):
    calls = 0

    async def upstream(_request):
        nonlocal calls
        calls += 1
        if calls == 1:
            await asyncio.sleep(10)
        return httpx.Response(200, json={
            "id": "synthetic", "created": 0, "model": adapter.MODEL,
            "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "ready"}}],
        })

    monkeypatch.setattr(adapter, "COMPLETION_TIMEOUT", 0.05)
    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream), base_url="http://ollama") as ollama:
        monkeypatch.setattr(adapter.app.state, "client", ollama, raising=False)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=adapter.app), base_url="http://adapter",
        ) as client:
            request = {"model": adapter.MODEL, "stream": stream,
                       "messages": [{"role": "user", "content": "synthetic request"}]}
            first = await client.post("/v1/chat/completions", json=request)
            second = await client.post("/v1/chat/completions", json=request)
    assert first.status_code == second.status_code == 200
    if stream:
        assert first.text.endswith("data: [DONE]\n\n")
        first_delta = json.loads(first.text.splitlines()[0].removeprefix("data: "))
        assert "逾時" in first_delta["choices"][0]["delta"]["content"]
        assert "ready" in second.text
    else:
        assert "逾時" in first.json()["choices"][0]["message"]["content"]
        assert second.json()["choices"][0]["message"]["content"] == "ready"


def test_repeated_reads_stop_inside_a_turn_and_are_allowed_after_writes():
    first = {"name": "read", "arguments": '{"path":"fixture.py"}'}
    second = {"name": "read", "arguments": '{"path":"test_fixture.py"}'}
    messages = [
        {"role": "user"},
        {"role": "assistant", "tool_calls": [{"function": first}]},
        {"role": "tool"},
        {"role": "assistant", "tool_calls": [{"function": second}]},
        {"role": "tool"},
    ]
    assert adapter.repeated_tool_call(messages, first)
    messages.extend([
        {"role": "assistant", "tool_calls": [{"function": {"name": "edit"}}]},
        {"role": "tool"},
    ])
    assert not adapter.repeated_tool_call(messages, first)
    messages.append({"role": "user"})
    assert not adapter.repeated_tool_call(messages, second)


@pytest.mark.parametrize("path", ["alpha/guide.html", "beta/README.md", "gamma/config.toml"])
async def test_file_read_allows_next_tool_to_follow_current_request(monkeypatch, path):
    shell_call = {"name": "shell", "arguments": {"command": "python --version"}}

    async def upstream(request):
        payload = json.loads(request.content)
        if request.url.path == "/api/chat":
            return httpx.Response(200, json={"message": {"content": '{"matches":true}'}})
        assert request.url.path == "/v1/chat/completions"
        assert payload["messages"][-1]["content"] == f"Read file {path}, lines 1-3"
        return httpx.Response(200, json={
            "id": "synthetic", "created": 0, "model": adapter.MODEL,
            "choices": [{"finish_reason": "stop", "message": {
                "role": "assistant", "content": json.dumps(shell_call),
            }}],
        })

    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream), base_url="http://ollama") as ollama:
        monkeypatch.setattr(adapter.app.state, "client", ollama, raising=False)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=adapter.app), base_url="http://adapter",
        ) as client:
            response = await client.post("/v1/chat/completions", json={
                "model": adapter.MODEL,
                "messages": [
                    {"role": "system", "content": "Workspace file hints: synthetic fixture."},
                    {"role": "user", "content": "Read the guide and then run the version check."},
                    {"role": "tool", "content": f"Read file {path}, lines 1-3"},
                ],
                "tools": [{"type": "function", "function": {"name": "shell", "parameters": {
                    "type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"],
                }}}],
            })
    choice = response.raise_for_status().json()["choices"][0]
    assert choice["finish_reason"] == "tool_calls"
    function = choice["message"]["tool_calls"][0]["function"]
    assert function["name"] == shell_call["name"]
    assert json.loads(function["arguments"]) == shell_call["arguments"]


async def test_compaction_preserves_pending_work_when_model_returns_no_text(monkeypatch):
    async def upstream(request):
        payload = json.loads(request.content)
        assert request.url.path == "/api/chat"
        assert "tools" not in payload
        return httpx.Response(200, json={"message": {"content": ""}})

    prompt = "\n".join([adapter.COMPACTION_PREFIXES[0], "<template>", *adapter.COMPACTION_HEADINGS])
    messages = [
        {"role": "user", "content": "Verify fixture.py before running anything."},
        {"role": "tool", "content": "Read file fixture.py, lines 1-2"},
        {"role": "user", "content": "Run the approved fixture check next."},
        {"role": "user", "content": prompt},
    ]
    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream), base_url="http://ollama") as ollama:
        monkeypatch.setattr(adapter.app.state, "client", ollama, raising=False)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=adapter.app), base_url="http://adapter",
        ) as client:
            response = await client.post("/v1/chat/completions", json={
                "model": adapter.MODEL, "messages": messages, "stream": True,
                "tools": [{"type": "function", "function": {"name": "read"}}],
            })
    assert response.text.endswith("data: [DONE]\n\n")
    result = json.loads(response.text.splitlines()[0].removeprefix("data: "))
    delta = result["choices"][0]["delta"]
    assert "tool_calls" not in delta
    assert all(heading in delta["content"] for heading in adapter.COMPACTION_HEADINGS)
    assert "fixture.py" in delta["content"]
    assert "Run the approved fixture check next." in delta["content"]


def test_restored_checkpoint_precedes_live_follow_up():
    messages = [
        {"role": "system", "content": "Workspace policy"},
        {"role": "user", "content": "<conversation-checkpoint>Earlier label: ORCHID-417</conversation-checkpoint>"},
        {"role": "user", "content": "What was the label?"},
    ]
    restored = adapter.restore_checkpoint(messages)
    assert len(restored) == 2
    assert restored[0] == messages[0]
    assert "ORCHID-417" in restored[1]["content"]
    assert restored[1]["content"].endswith("Current user request:\nWhat was the label?")


@pytest.mark.parametrize("selection", [0, 1])
async def test_unfinished_reply_uses_declared_tool_only_when_selected(selection):
    requests = []
    tool = {"type": "function", "function": {"name": "shell", "parameters": {
        "type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"],
    }}}

    async def upstream(request):
        payload = json.loads(request.content)
        requests.append(payload)
        if len(requests) == 1:
            content = json.dumps({"choice": selection})
        else:
            content = json.dumps({"name": "shell", "arguments": {"command": "python --version"}})
        return httpx.Response(200, json={"message": {"content": content}})

    conversation = {"messages": [{"role": "user", "content": "Run the version check."}]}
    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream), base_url="http://ollama") as ollama:
        calls = await adapter.unfinished_action(ollama, conversation, [tool], "I will check.")
    if selection:
        assert len(requests) == 2
        assert calls[0]["function"]["name"] == "shell"
    else:
        assert len(requests) == 1
        assert calls == []


async def test_tool_intent_check_treats_earlier_operations_as_context():
    async def upstream(request):
        payload = json.loads(request.content)
        context = json.loads(payload["messages"][-1]["content"])
        assert context["latest_request"] == "What did the report say?"
        assert context["earlier_user_messages"] == ["Run the fixture check."]
        return httpx.Response(200, json={"message": {"content": '{"matches":false}'}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream), base_url="http://ollama") as ollama:
        assert not await adapter.tool_matches_request(ollama, [
            {"role": "user", "content": "Run the fixture check."},
            {"role": "user", "content": "What did the report say?"},
        ], {"name": "shell", "arguments": '{"command":"python --version"}'})
