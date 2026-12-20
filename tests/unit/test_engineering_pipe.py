import json

import httpx
import pytest

from local_ai.open_webui_pipe import Pipe, identifier, model_id


@pytest.mark.asyncio
async def test_open_webui_pipe_binds_user_and_original_message_and_never_executes_client_tools():
    posts = []

    async def owns(user, chat):
        return user == "owner" and chat == "chat"

    def handler(request):
        if request.url.path.endswith("/desktop"):
            return httpx.Response(200, json={"models": ["fixture-model"]})
        if request.method == "POST":
            posts.append((request.url.path, json.loads(request.content)))
            return httpx.Response(200, json={"new": not len(posts) > 1})
        return httpx.Response(200, text=json.dumps({"type": "completed", "text": "fixture result"}) + "\n")

    class Fixture(Pipe):
        def client(self):
            return httpx.AsyncClient(base_url="http://127.0.0.1:13101", transport=httpx.MockTransport(handler))

    pipe = Fixture("", "", owns)
    body = {"model": model_id("fixture-model"), "messages": [{"role": "user", "content": "test project"}],
            "full": True, "tools": [{"unsafe": True}]}
    metadata = {"chat_id": "chat", "user_message_id": "original"}
    for assistant in ("first", "regenerated"):
        reply = [part async for part in pipe.pipe(body, {"id": "owner"}, {**metadata, "message_id": assistant})]
        assert reply == ["fixture result"]
    assert posts[0] == posts[1]
    assert posts[0][1]["task"] == identifier("owner", "chat", "original")
    assert not {"full", "tools"}.intersection(posts[0][1])
    denied = [part async for part in pipe.pipe(body, {"id": "other"}, metadata)]
    assert "所有權" in denied[0]
    assert len(posts) == 2
