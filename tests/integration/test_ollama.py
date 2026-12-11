import os

import pytest
from fastapi.testclient import TestClient

from local_ai.main import create_app

# 此組測試需要已啟動的本機 Ollama 與模型。可獨立用 pytest -m integration 執行。
pytestmark = pytest.mark.integration


def test_live_ollama_gateway():
    model = os.environ.get("LOCAL_AI_TEST_MODEL", "qwen2.5-coder:7b")
    body = {"model": model, "messages": [{"role": "user", "content": "Return the word OK."}]}
    with TestClient(create_app(), base_url="http://localhost") as client:
        models = client.get("/api/v1/models")
        assert models.status_code == 200, models.text
        assert model in {item["name"] for item in models.json()["models"]}
        response = client.post("/api/v1/chat", json=body)
        assert response.status_code == 200 and response.json()["message"]["content"].strip()
        stream = client.post("/api/v1/chat/stream", json=body)
        assert "event: message" in stream.text and "event: done" in stream.text
