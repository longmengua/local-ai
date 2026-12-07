"""模型介面與 Ollama 轉接層，負責在 API 資料和上游協定間轉換。"""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, Protocol

import httpx
from pydantic import BaseModel, Field


class Message(BaseModel):
    role: str = Field(pattern=r"^(system|user|assistant)$")
    content: str = Field(min_length=1, max_length=65536)


class Chat(BaseModel):
    # 模型欄位接受帶 tag 的識別字。Provider 另外確認模型已在本機安裝。
    model: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*:[a-zA-Z0-9][a-zA-Z0-9_.-]*$")
    messages: list[Message] = Field(min_length=1, max_length=32)


class Provider(Protocol):
    """結構式介面。符合方法簽章的上游或替身都可使用。"""

    async def models(self) -> dict[str, Any]: ...
    async def chat(self, request: Chat) -> dict[str, Any]: ...
    def stream(self, request: Chat) -> AsyncIterator[dict[str, Any]]: ...


class Ollama:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client

    @staticmethod
    @asynccontextmanager
    async def connection(timeout: float) -> AsyncIterator[Provider]:
        # 使用固定本機端點，忽略環境代理並停用 HTTP 重導。
        async with httpx.AsyncClient(
            base_url="http://127.0.0.1:11434", timeout=timeout,
            trust_env=False, follow_redirects=False,
        ) as client:
            yield Ollama(client)

    async def models(self) -> dict[str, Any]:
        response = await self.client.get("/api/tags")
        response.raise_for_status()
        return dict(response.json())

    async def payload(self, request: Chat, stream: bool) -> dict[str, Any]:
        if request.model.lower().endswith(("-cloud", ":cloud")):
            raise ModelUnavailable
        # 查 /api/tags 確認權重已下載，推論路徑不主動 pull 模型。
        models = await self.models()
        if not any(model["name"] == request.model for model in models["models"]):
            raise ModelUnavailable
        return {**request.model_dump(), "stream": stream}

    async def chat(self, request: Chat) -> dict[str, Any]:
        response = await self.client.post("/api/chat", json=await self.payload(request, False))
        response.raise_for_status()
        data = dict(response.json())
        if data.get("error") or not data.get("done"):
            raise ValueError("Incomplete upstream response")
        return data

    async def stream(self, request: Chat) -> AsyncIterator[dict[str, Any]]:
        payload = await self.payload(request, True)
        async with self.client.stream("POST", "/api/chat", json=payload) as response:
            response.raise_for_status()
            # 上游為 NDJSON。把完整的一行轉成 dict 再交給 Gateway。
            async for line in response.aiter_lines():
                if not line:
                    continue
                data = dict(json.loads(line))
                if data.get("error"):
                    raise ValueError("Upstream model error")
                yield data
                if data.get("done"):
                    return
        # EOF 早於 done，表示上游未完成，後續不可計為成功。
        raise ValueError("Incomplete upstream stream")


class ModelUnavailable(Exception):
    """指定模型不適用於此本機上游。"""
