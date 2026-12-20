"""Negotiation and complete-frame assembly for the local Ollama agent."""

import asyncio
import json
from collections.abc import Callable
from time import monotonic
from typing import Any

import httpx

from local_ai.admission_policy import OUTPUT_BUDGET, AdmissionPolicy

STRATEGIES = {"Instant": 5, "Low": 10, "Medium": 25, "High": 50, "Extra High": 100}


def thinking_option(metadata: dict[str, Any], strategy: str) -> str | bool | None:
    values = (metadata.get("thinking") or {}).get("values", [])
    if not isinstance(values, list) or not values or strategy == "Auto":
        return None
    if all(isinstance(value, bool) for value in values):
        choice = strategy != "Instant"
        return choice if choice in values else None
    levels = [value for value in values if isinstance(value, str)]
    preferred = {"Instant": "low", "Low": "low", "Medium": "medium", "High": "high"}.get(strategy)
    if strategy == "Instant" and any(value is False for value in values):
        return False
    if preferred in levels:
        return preferred
    if strategy == "Extra High":
        return next((value for value in ("extra_high", "xhigh", "high", "medium", "low") if value in levels), None)
    return None


class LocalProvider:
    def __init__(self, port: int):
        self.inference = asyncio.Lock()
        self.base = f"http://127.0.0.1:{port}"

    def connection(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.base, timeout=httpx.Timeout(110, connect=4), trust_env=False)

    async def inventory(self) -> list[dict[str, Any]]:
        async with self.connection() as client:
            result = (await client.get("/api/tags")).raise_for_status().json()
        return [row for row in result["models"] if not (row.get("remote_host") or row.get("remote_model"))]

    async def models(self) -> list[str]:
        return [row["name"] for row in await self.inventory()]

    async def version(self) -> str:
        async with self.connection() as client:
            value = (await client.get("/api/version")).raise_for_status().json().get("version")
        if not isinstance(value, str) or not value:
            raise ValueError("Ollama 版本未知")
        return value

    async def running(self) -> list[dict[str, Any]]:
        async with self.connection() as client:
            data = (await client.get("/api/ps")).raise_for_status().json()
        return list(data["models"])

    async def metadata(self, model: str) -> dict[str, Any]:
        async with self.connection() as client:
            result: dict[str, Any] = (await client.post("/api/show", json={"model": model})).raise_for_status().json()
        if result.get("remote_host") or result.get("remote_model"):
            raise ValueError("禁止使用遠端模型")
        return result

    async def turn(self, model: str, messages: list[dict[str, Any]], *, tools: list[dict[str, Any]] | None,
                   structured: bool, think: str | bool | None, emit: Callable[..., None],
                   context: int = AdmissionPolicy.context, predict: int = OUTPUT_BUDGET, keep_alive: str | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {"model": model, "messages": messages, "stream": True,
                                "options": {"num_ctx": context, "num_predict": predict, "temperature": 0}}
        if keep_alive is not None:
            body["keep_alive"] = keep_alive
        if tools:
            body["tools"] = tools
        if structured:
            body["format"] = "json"
        if think is not None:
            body["think"] = think
        answer = ""
        calls: list[dict[str, Any]] = []
        frames = 0
        text_frames = 0
        thinking_frames = 0
        started = monotonic()
        first_ms = None
        async with self.inference, self.connection() as client, client.stream("POST", "/api/chat", json=body) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line:
                    continue
                frames += 1
                frame = json.loads(line)
                if frame.get("error"):
                    raise ValueError(str(frame["error"])[:350])
                message = frame.get("message") or {}
                answer += str(message.get("content") or "")
                if message.get("thinking"):
                    thinking_frames += 1
                if message.get("content"):
                    text_frames += 1
                if first_ms is None and (message.get("content") or message.get("tool_calls")):
                    first_ms = round((monotonic() - started) * 1000)
                calls.extend(message.get("tool_calls") or [])
                if len(answer) > 65000 or len(calls) > 24:
                    raise ValueError("模型回應超過限制")
                if frame.get("done"):
                    emit("inference", input_tokens=frame.get("prompt_eval_count"), output_tokens=frame.get("eval_count"),
                         thinking=think, stop_reason=frame.get("done_reason"))
                    if frame.get("done_reason") == "length" and structured:
                        # A syntactically complete object is still usable at the generation boundary.
                        json.loads(answer)
                    eval_time = frame.get("eval_duration") or 0
                    return {"role": "assistant", "content": answer, "tool_calls": calls, "metrics": {
                        "frames": frames, "text_frames": text_frames, "thinking_frames": thinking_frames, "input_tokens": frame.get("prompt_eval_count"),
                        "output_tokens": frame.get("eval_count"), "first_ms": first_ms,
                        "elapsed_ms": round((monotonic() - started) * 1000),
                        "tokens_per_sec": round((frame.get("eval_count") or 0) * 1e9 / eval_time, 2) if eval_time else None,
                    }}
        raise ValueError("Ollama 串流中斷，未收到完成事件")
