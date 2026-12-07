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
    model: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*:[a-zA-Z0-9][a-zA-Z0-9_.-]*$")
    messages: list[Message] = Field(min_length=1, max_length=32)


class Provider(Protocol):
    async def models(self) -> dict[str, Any]: ...
    async def chat(self, request: Chat) -> dict[str, Any]: ...
    def stream(self, request: Chat) -> AsyncIterator[dict[str, Any]]: ...


class Ollama:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client

    @staticmethod
    @asynccontextmanager
    async def connection(timeout: float) -> AsyncIterator[Provider]:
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
            async for line in response.aiter_lines():
                if not line:
                    continue
                data = dict(json.loads(line))
                if data.get("error"):
                    raise ValueError("Upstream model error")
                yield data
                if data.get("done"):
                    return
        raise ValueError("Incomplete upstream stream")


class ModelUnavailable(Exception):
    pass
