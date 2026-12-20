"""開發用 Gateway：驗證請求、呼叫本機模型並輸出可追蹤的結果。"""

import asyncio
import json
import logging
import os
import platform
import re
import shutil
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass
from typing import Any

import httpx
import psutil
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from local_ai.config.settings import Settings
from local_ai.desktop_api import install_desktop
from local_ai.models.provider import Chat, ModelUnavailable, Ollama, Provider

logger = logging.getLogger("local_ai")


@dataclass
class Metrics:
    """程序內統計。重啟歸零，多個 worker 也各自維護一份。"""

    completed: int = 0
    errors: int = 0
    prompt_tokens: int = 0
    output_tokens: int = 0
    last_latency_ms: float = 0
    last_output_tokens_per_second: float = 0
    last_model: str = ""

    def record(self, data: dict[str, Any], started: float, model: str) -> None:
        self.completed += 1
        self.prompt_tokens += int(data.get("prompt_eval_count", 0))
        output = int(data.get("eval_count", 0))
        # Ollama 的生成時間以奈秒計算，與整體 HTTP 請求時間分開。
        duration = int(data.get("eval_duration", 0))
        self.output_tokens += output
        self.last_output_tokens_per_second = output * 1e9 / duration if duration > 0 else 0
        self.last_latency_ms = (time.monotonic() - started) * 1000
        self.last_model = model


def upstream_error(error: Exception) -> HTTPException:
    """轉換上游錯誤，避免把模型伺服器細節或輸入帶回瀏覽器。"""
    if isinstance(error, ModelUnavailable):
        return HTTPException(404, "Local model unavailable")
    if isinstance(error, (TimeoutError, httpx.TimeoutException)):
        return HTTPException(504, "Local model timeout")
    return HTTPException(502, "Local model service error")


def create_app(settings: Settings | None = None, provider: Provider | None = None) -> FastAPI:
    """建立 app。測試可傳入假 Provider，以隔開 HTTP 與 GPU 依賴。"""
    settings = settings or Settings()
    limit = asyncio.Semaphore(settings.concurrency)
    metrics = Metrics()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if provider is not None:
            app.state.provider = provider
            yield
            return
        # 讓整個 app 重用 HTTP client。lifespan 結束時釋放連線池。
        async with Ollama.connection(settings.timeout) as ollama:
            app.state.provider = ollama
            yield

    app = FastAPI(title="Local AI", lifespan=lifespan, docs_url=None, redoc_url=None)
    # Host 檢查與 Uvicorn 的監聽位址互補，各自處理不同層的限制。
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
        # Pydantic 原始錯誤可能包含不合法輸入的值。
        return JSONResponse({"detail": "Invalid request"}, status_code=422)

    @app.middleware("http")
    async def request_id(request: Request, call_next: Any) -> Response:
        if os.environ.get("LOCAL_AI_DESKTOP_ACCESS") and request.url.path.rstrip("/") in {"/api/v1/chat", "/api/v1/chat/stream"}:
            return JSONResponse({"detail": "Desktop chat requires the Open WebUI Agent Pipe"}, status_code=403)
        incoming = request.headers.get("x-request-id", "")
        identifier = incoming if re.fullmatch(r"[0-9a-f]{32}", incoming) else uuid.uuid4().hex
        request.state.request_id = identifier
        # CLI 請求通常沒有 Origin，瀏覽器的 POST 則限制在本機開發頁面。
        desktop_port = os.environ.get("LOCAL_AI_WEB_PORT", "3100")
        origins = {None, "http://127.0.0.1:8000", "http://localhost:8000"}
        if request.url.path.startswith("/api/local-ai/desktop/"):
            origins.add(f"http://127.0.0.1:{desktop_port}")
        if request.method == "POST" and request.headers.get("origin") not in origins:
            return JSONResponse({"detail": "Origin rejected"}, status_code=403)
        response: Response = await call_next(request)
        response.headers["x-request-id"] = identifier
        logger.info(json.dumps({"request_id": identifier, "method": request.method,
                                "status": response.status_code}))
        return response

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "mode": settings.mode}

    @app.get("/api/v1/system/info")
    async def system_info() -> dict[str, Any]:
        return {"os": platform.system(), "python": platform.python_version(),
                "cpu_percent": psutil.cpu_percent(), "ram_percent": psutil.virtual_memory().percent}

    @app.get("/api/v1/system/gpu")
    async def gpu() -> dict[str, Any]:
        binary = shutil.which("nvidia-smi") or "/usr/lib/wsl/lib/nvidia-smi"
        try:
            # 透過非同步 subprocess 讀 GPU 資訊，避免阻塞其他請求。
            process = await asyncio.create_subprocess_exec(
                binary, "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                "--format=csv,noheader,nounits", stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                output, _ = await asyncio.wait_for(process.communicate(), 5)
            except TimeoutError:
                if process.returncode is None:
                    process.kill()
                await process.wait()
                return {"available": False}
        except OSError:
            return {"available": False}
        return {"available": process.returncode == 0, "devices": [
            dict(zip(("name", "utilization_pct", "used_mib", "total_mib", "temperature_c"),
                     map(str.strip, line.split(",")), strict=False))
            for line in output.decode(errors="replace").splitlines()
        ]}

    @app.get("/api/v1/models")
    async def models(request: Request) -> dict[str, Any]:
        local: Provider = request.app.state.provider
        try:
            async with asyncio.timeout(settings.timeout):
                return await local.models()
        except (httpx.HTTPError, ValueError, TimeoutError) as error:
            raise upstream_error(error) from error

    @app.post("/api/v1/chat")
    async def chat(body: Chat, request: Request) -> dict[str, Any]:
        local: Provider = request.app.state.provider
        # 名額用滿立即回 429，避免把推論請求堆在 API 內排隊。
        if limit.locked():
            raise HTTPException(429, "Inference busy")
        async with limit:
            started = time.monotonic()
            try:
                async with asyncio.timeout(settings.timeout):
                    result = await local.chat(body)
                metrics.record(result, started, body.model)
                return result
            except (httpx.HTTPError, ValueError, TimeoutError, ModelUnavailable) as error:
                metrics.errors += 1
                raise upstream_error(error) from error

    @app.post("/api/v1/chat/stream")
    async def stream(body: Chat, request: Request) -> StreamingResponse:
        local: Provider = request.app.state.provider
        if limit.locked():
            raise HTTPException(429, "Inference busy")
        # 先取得名額再送 HTTP headers，這時仍可用 HTTP 429 表示忙碌。
        await limit.acquire()

        async def events() -> AsyncIterator[str]:
            started = time.monotonic()
            try:
                async with asyncio.timeout(settings.timeout):
                    async for item in local.stream(body):
                        if item.get("done"):
                            metrics.record(item, started, body.model)
                        yield f"event: {'done' if item.get('done') else 'message'}\ndata: {json.dumps(item)}\n\n"
            except (httpx.HTTPError, ValueError, TimeoutError, ModelUnavailable) as error:
                # 串流開始後已送出 HTTP headers，改用 SSE 事件傳送錯誤。
                metrics.errors += 1
                yield f"event: error\ndata: {json.dumps(upstream_error(error).detail)}\n\n"
            finally:
                # 生成器結束或在讀取時被取消，都要釋放此請求的名額。
                limit.release()

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store"})

    @app.get("/api/v1/metrics")
    async def get_metrics() -> dict[str, Any]:
        return asdict(metrics)

    @app.get("/", response_class=HTMLResponse)
    async def dashboard() -> str:
        from local_ai.monitoring.dashboard import HTML

        return HTML

    install_desktop(app)
    return app


app = create_app()
