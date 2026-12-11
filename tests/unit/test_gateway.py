import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from local_ai.config.settings import Settings
from local_ai.main import create_app
from local_ai.models.provider import ModelUnavailable, Ollama

MODEL = "qwen2.5-coder:7b"
PAYLOAD = {"model": MODEL, "messages": [{"role": "user", "content": "SYNTHETIC_SENSITIVE"}]}
RESULT = {"done": True, "prompt_eval_count": 4, "eval_count": 2, "eval_duration": 1000000}


class Fake:
    """固定結果的測試替身，可驗證 Gateway 契約而不載入模型。"""

    async def models(self):
        return {"models": [{"name": MODEL}]}

    async def chat(self, request):
        return RESULT

    async def stream(self, request):
        yield {"message": {"content": "OK"}}
        yield RESULT


def test_gateway(caplog):
    with TestClient(create_app(provider=Fake()), base_url="http://localhost") as client, caplog.at_level("INFO", logger="local_ai"):
        health = client.get("/health")
        assert health.json() == {"status": "ok", "mode": "OFFLINE"}
        assert len(health.headers["x-request-id"]) == 32
        assert client.get("/api/v1/models").json()["models"][0]["name"] == MODEL
        assert client.post("/api/v1/chat", json=PAYLOAD).json() == RESULT
        response = client.post("/api/v1/chat/stream", json=PAYLOAD)
        assert "text/event-stream" in response.headers["content-type"]
        assert "event: message" in response.text and "event: done" in response.text
        metrics = client.get("/api/v1/metrics").json()
        assert metrics["completed"] == 2 and metrics["prompt_tokens"] == 8
        invalid = client.post("/api/v1/chat", json={**PAYLOAD, "model": "SYNTHETIC_SENSITIVE"})
        assert invalid.status_code == 422
        assert "SYNTHETIC_SENSITIVE" not in invalid.text + caplog.text


@pytest.mark.parametrize("error, status", [(TimeoutError, 504), (ValueError, 502),
                                          (ModelUnavailable, 404)])
def test_errors(error, status):
    class Failing(Fake):
        async def chat(self, request):
            raise error("SYNTHETIC_SENSITIVE")

    with TestClient(create_app(provider=Failing()), base_url="http://localhost") as client:
        response = client.post("/api/v1/chat", json=PAYLOAD)
        assert response.status_code == status
        assert "SYNTHETIC_SENSITIVE" not in response.text


async def test_active_timeout():
    class Slow(Fake):
        async def chat(self, request):
            await asyncio.sleep(10)

    app = create_app(Settings(timeout=0.02), Slow())
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://localhost",
    ) as client:
        assert (await client.post("/api/v1/chat", json=PAYLOAD)).status_code == 504


async def test_concurrency():
    # 讓測試知道第一個請求確實占著名額，再送第二個請求。
    entered = asyncio.Event()
    release = asyncio.Event()

    class Busy(Fake):
        async def chat(self, request):
            entered.set()
            await release.wait()
            return RESULT

    app = create_app(provider=Busy())
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://localhost",
    ) as client:
        async with asyncio.TaskGroup() as tasks:
            ongoing = tasks.create_task(client.post("/api/v1/chat", json=PAYLOAD))
            await asyncio.wait_for(entered.wait(), 1)
            assert (await client.post("/api/v1/chat/stream", json=PAYLOAD)).status_code == 429
            release.set()
        assert ongoing.result().status_code == 200


async def test_ollama_provider():
    def route(request):
        assert request.url.host == "127.0.0.1"
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": MODEL}]})
        return httpx.Response(200, json=RESULT)

    from local_ai.models.provider import Chat

    async with httpx.AsyncClient(base_url="http://127.0.0.1:11434",
                                 transport=httpx.MockTransport(route)) as client:
        provider = Ollama(client)
        assert await provider.chat(Chat.model_validate(PAYLOAD)) == RESULT
        with pytest.raises(ModelUnavailable):
            await provider.chat(Chat.model_validate({**PAYLOAD, "model": "unknown:latest"}))
