"""Authenticated desktop entry points mounted on the existing FastAPI app."""

import asyncio
import json
import os
import secrets
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from local_ai.agent import Agent, Session
from local_ai.providers import LocalProvider


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class RequestTurn(Body):
    task: str
    model: str
    prompt: str = Field(min_length=1, max_length=16000)
    attachments: list[str] = Field(default_factory=list, max_length=8)
    thinking: Literal["Auto", "Instant", "Low", "Medium", "High", "Extra High"] = "Auto"


class StopRequest(Body):
    task: str | None = None


class Approval(Body):
    allow: bool


class ModelControl(Body):
    model: str = Field(min_length=1, max_length=200)
    action: Literal["pause", "cancel", "resume", "retry"]


class Permission(Body):
    full: bool


def install_desktop(app: FastAPI) -> None:
    access = os.environ.get("LOCAL_AI_DESKTOP_ACCESS")
    host = os.environ.get("LOCAL_AI_DESKTOP_HOST")
    if not access or not host or secrets.compare_digest(access, host):
        return
    workspace = Path(os.environ["LOCAL_AI_WORKSPACE"])
    state = Path(os.environ["LOCAL_AI_DESKTOP_STATE"])
    asset_dir = Path(__file__).with_name("desktop_web")
    agent = Agent(state, workspace, LocalProvider(int(os.environ["LOCAL_AI_OLLAMA_PORT"])))

    def require(request: Request, *, native: bool = False) -> None:
        provided = request.headers.get("authorization", "")
        expected = host if native else access
        if request.client is None or request.client.host != "127.0.0.1" or not secrets.compare_digest(
            provided, f"Bearer {expected}"
        ):
            raise HTTPException(403, "桌面身分驗證失敗")

    def identifier(value: str) -> str:
        try:
            return str(UUID(value))
        except ValueError as error:
            raise HTTPException(422, "識別碼不合法") from error

    def get_session(value: str) -> Session:
        try:
            return agent.session(identifier(value))
        except ValueError as error:
            raise HTTPException(429, str(error)) from error

    def check_task(session: Session, value: str) -> str:
        task = identifier(value)
        if agent.tasks.get(task) != session.identifier:
            raise HTTPException(404, "找不到本對話的任務")
        return task

    @app.get("/agent", include_in_schema=False)
    @app.get("/agent/{asset}", include_in_schema=False)
    async def desktop(asset: str = "index.html") -> FileResponse:
        if asset not in {"index.html", "agent.css", "agent.js"}:
            raise HTTPException(404)
        return FileResponse(asset_dir / asset, headers={
            "Cache-Control": "no-store", "Content-Security-Policy": "default-src 'self'; object-src 'none'; frame-ancestors 'none'",
            "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff",
        })

    @app.get("/api/local-ai/desktop")
    async def setup(request: Request) -> dict[str, object]:
        require(request)
        await agent.admission.scan()
        agent.admission.schedule()
        models = [name for name in agent.admission.catalog if agent.admission.compatible(name)]
        return {"workspace": str(agent.workspace), "models": models, "selected": os.environ.get("LOCAL_AI_SELECTED_MODEL"),
                "admission": agent.admission.snapshot()}

    @app.get("/api/local-ai/desktop/models/report")
    async def model_report(request: Request) -> FileResponse:
        require(request)
        report = state / "MODEL_COMPATIBILITY_REPORT.html"
        if not report.exists():
            raise HTTPException(404, "驗證報告尚未產生")
        return FileResponse(report, filename=report.name, headers={"Cache-Control": "no-store"})

    @app.post("/api/local-ai/desktop/models/control")
    async def model_control(body: ModelControl, request: Request) -> dict[str, Any]:
        require(request)
        if body.model not in agent.admission.catalog:
            raise HTTPException(404, "模型不存在")
        await agent.admission.control(body.model, body.action)
        return agent.admission.snapshot()

    @app.get("/api/local-ai/desktop/conversations")
    async def conversations(request: Request) -> list[dict[str, str]]:
        require(request)
        return agent.journal.conversations()

    @app.get("/api/local-ai/desktop/{session}/history")
    async def saved_history(session: str, request: Request) -> dict[str, object]:
        require(request)
        active = get_session(session)
        return {"messages": active.history, "full": active.full}

    @app.post("/api/local-ai/desktop/{session}/turn")
    async def start(session: str, turn: RequestTurn, request: Request) -> dict[str, object]:
        require(request)
        await agent.admission.scan()
        if not agent.admission.compatible(turn.model):
            agent.admission.schedule()
            raise HTTPException(409, "模型尚未通過能力驗證")
        if sum(map(len, turn.attachments)) > 18000:
            raise HTTPException(413, "附件文字超過本機 Agent 限制")
        task = identifier(turn.task)
        previously_started = bool(agent.journal.since(task, 0))
        if not agent.start(get_session(session), task, turn.model, turn.prompt, turn.thinking, turn.attachments):
            raise HTTPException(409, "此對話已有任務執行中，或識別碼無效")
        return {"task": task, "new": not previously_started}

    @app.get("/api/local-ai/desktop/{session}/events/{task}")
    async def stream(session: str, task: str, request: Request, after: int = 0) -> StreamingResponse:
        require(request)
        task = check_task(get_session(session), task)

        async def events() -> AsyncIterator[str]:
            nonlocal after
            while not await request.is_disconnected():
                agent.journal.changed.clear()
                for event in agent.journal.since(task, after):
                    after = event["seq"]
                    yield json.dumps(event, ensure_ascii=False) + "\n"
                    if event["type"] in {"completed", "failed", "cancelled"}:
                        return
                try:
                    await asyncio.wait_for(agent.journal.changed.wait(), 5)
                except TimeoutError:
                    yield "\n"

        return StreamingResponse(events(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store"})

    @app.post("/api/local-ai/desktop/{session}/stop")
    async def stop(session: str, request: Request, body: StopRequest) -> dict[str, bool]:
        require(request)
        active = get_session(session)
        if body.task and active.active_task != identifier(body.task):
            return {"ok": False}
        await agent.cancel(active)
        return {"ok": True}

    @app.post("/api/local-ai/desktop/{session}/approval/{task}/{call}")
    async def approve(session: str, task: str, call: str, body: Approval, request: Request) -> dict[str, bool]:
        require(request)
        target = agent.approvals.get((check_task(get_session(session), task), call))
        if target is None or target.done():
            raise HTTPException(409, "授權請求已結束")
        target.set_result(body.allow)
        return {"ok": True}

    @app.post("/api/local-ai/desktop/{session}/permission")
    async def permission(session: str, body: Permission, request: Request) -> dict[str, bool]:
        require(request, native=True)
        active = get_session(session)
        was_full, active.full = active.full, body.full
        if was_full and not body.full:
            await agent.cancel(active)
        return {"full": active.full}
