"""Open WebUI Pipe adapter. Open WebUI owns the visible transcript."""
import asyncio
import hashlib
import json
from collections.abc import AsyncIterator
from typing import Any
from uuid import NAMESPACE_URL, uuid5

import httpx

PIPE_ID = "local-ai-engineer"
TERMINAL = {"completed", "failed", "cancelled"}
STRATEGIES = {"auto": "Auto", "instant": "Instant", "low": "Low", "medium": "Medium", "high": "High",
              "extra_high": "Extra High", "xhigh": "Extra High"}


def identifier(*parts: str) -> str:
    return str(uuid5(NAMESPACE_URL, json.dumps(["local-ai-open-webui", *parts], ensure_ascii=False)))


def model_id(name: str) -> str:
    return f"{PIPE_ID}.{hashlib.sha256(name.encode()).hexdigest()[:32]}"


def user_text(body: dict[str, Any]) -> tuple[str, bool]:
    latest: dict[str, Any] = next((row for row in reversed(body.get("messages", [])) if row.get("role") == "user"), {})
    content = latest.get("content", "")
    if isinstance(content, str):
        return content, False
    if not isinstance(content, list):
        return "", True
    text = [part["text"] for part in content if isinstance(part, dict) and part.get("type") == "text"
            and isinstance(part.get("text"), str)]
    return "\n".join(text), len(text) != len(content)


class Pipe:
    def __init__(self, gateway: str, secret: str, resolve_chat: Any, read_attachments: Any = None):
        self.gateway, self.secret, self.resolve_chat = gateway, secret, resolve_chat
        self.read_attachments = read_attachments

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.gateway, headers={"Authorization": f"Bearer {self.secret}"},
                                 timeout=httpx.Timeout(25, read=120), trust_env=False)

    async def discover(self) -> dict[str, Any]:
        async with self.client() as client:
            response = (await client.get("/api/local-ai/desktop")).raise_for_status()
            return dict(response.json())

    async def pipe(self, body: dict[str, Any], __user__: dict[str, Any],
                   __metadata__: dict[str, Any], __event_emitter__: Any = None,
                   __event_call__: Any = None, __task__: str | None = None) -> AsyncIterator[str]:
        if __task__:  # Upstream background title/tag tasks must never invoke the Agent.
            yield "{}"
            return
        user, chat = __user__.get("id"), __metadata__.get("chat_id")
        message = __metadata__.get("user_message_id")
        upstream_message = __metadata__.get("user_message")
        if not message and isinstance(upstream_message, dict):
            message = upstream_message.get("id")
        if not (isinstance(user, str) and user and isinstance(chat, str) and chat and isinstance(message, str) and message):
            yield "請在已儲存的 Open WebUI 對話中送出訊息。"
            return
        if not await self.resolve_chat(user, chat):
            yield "無法驗證此對話的所有權。"
            return
        prompt, unsupported = user_text({"messages": [upstream_message]} if isinstance(upstream_message, dict) else body)
        if unsupported:
            yield "這次包含尚未支援的非文字附件。請使用純文字附件。"
            return
        if not prompt.strip():
            yield "沒有可處理的文字。"
            return
        session = identifier(user, chat)
        # Regeneration creates a new assistant ID. The original user message prevents replay.
        task = identifier(user, chat, message)
        route = f"/api/local-ai/desktop/{session}"
        reading = False
        approval: asyncio.Task[None] | None = None
        try:
            registry = await self.discover()
            candidate = next((name for name in registry["models"] if model_id(name) == body.get("model")), None)
            if candidate is None:
                yield "所選模型尚未通過本機能力驗證。"
                return
            params = __metadata__.get("params") or {}
            controls = (__metadata__.get("model_controls") or {}).get(body.get("model"), {})
            attachments = await self.read_attachments(user, __metadata__.get("files")) if self.read_attachments else []
            effort = str(controls.get("reasoning_effort") or params.get("reasoning_effort") or body.get("reasoning_effort") or "auto").lower()
            async with self.client() as client:
                response = await client.post(f"{route}/turn", json={
                    "task": task, "model": candidate, "prompt": prompt, "thinking": STRATEGIES.get(effort, "Auto"),
                    "attachments": attachments})
                if not response.is_success:
                    yield "無法啟動此對話的任務。請確認模型准入及目前執行狀態。"
                    return
                reading = response.json().get("new", True)
                async with client.stream("GET", f"{route}/events/{task}") as stream:
                    stream.raise_for_status()
                    async for line in stream.aiter_lines():
                        if not line:
                            continue
                        event = json.loads(line)
                        kind = event["type"]
                        if kind == "approval" and reading:
                            if approval:
                                await asyncio.gather(approval, return_exceptions=True)
                            approval = asyncio.create_task(self.approve(client, route, task, event, __event_call__))
                        elif kind == "tool_started" and __event_emitter__:
                            await __event_emitter__({"type": "status", "data": {
                                "description": f"正在執行 {event['tool']}", "done": False}})
                        elif kind == "tool_result":
                            receipt = event["result"]
                            heading = f"{event.get('tool') or '工具'} · {event['elapsed_ms']} ms"
                            details = {key: receipt[key] for key in
                                       ("verified", "path", "cwd", "command", "exit_code", "after_sha256", "diff", "error")
                                       if key in receipt}
                            fence = chr(96) * 3
                            data = json.dumps(details, ensure_ascii=False, indent=2)[:8000].replace(fence, "[code fence]")
                            yield f"\n\n<details><summary>{heading}</summary>\n\n{fence}json\n{data}\n{fence}\n\n</details>\n\n"
                        elif kind in TERMINAL:
                            reading = False
                            if __event_emitter__:
                                await __event_emitter__({"type": "status", "data": {
                                    "description": {"completed": "已完成", "failed": "任務未完成",
                                                    "cancelled": "已停止"}[kind], "done": True}})
                            yield str(event.get("text") or "")
                            return
        except (httpx.HTTPError, ValueError):
            yield "本機 Agent 或事件串流目前不可用。"
        finally:
            if approval:
                approval.cancel()
                await asyncio.gather(approval, return_exceptions=True)
            if reading:
                async def stop() -> None:
                    async with self.client() as client:
                        await client.post(f"{route}/stop", json={"task": task})
                try:
                    await asyncio.shield(stop())
                except (httpx.HTTPError, asyncio.CancelledError):
                    pass

    async def approve(self, client: httpx.AsyncClient, route: str, task: str, event: dict[str, Any],
                      ask: Any) -> None:
        accepted = False
        if ask:
            try:
                async with asyncio.timeout(35):
                    accepted = (await ask({"type": "confirmation", "data": {
                        "title": "核准本機操作", "message": f"{event['tool']}\n"
                        + json.dumps(event.get("arguments", {}), ensure_ascii=False, indent=2)[:5500]}})) is True
            except (TimeoutError, ValueError):
                pass
        await client.post(f"{route}/approval/{task}/{event['call_id']}", json={"allow": accepted})
