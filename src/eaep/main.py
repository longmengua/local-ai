import asyncio
import json
import logging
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

from eaep.config.settings import Settings
from eaep.models.provider import Chat, ModelUnavailable, Ollama, Provider

logger = logging.getLogger("eaep")


@dataclass
class Metrics:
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
        duration = int(data.get("eval_duration", 0))
        self.output_tokens += output
        self.last_output_tokens_per_second = output * 1e9 / duration if duration > 0 else 0
        self.last_latency_ms = (time.monotonic() - started) * 1000
        self.last_model = model


def upstream_error(error: Exception) -> HTTPException:
    if isinstance(error, ModelUnavailable):
        return HTTPException(404, "Local model unavailable")
    if isinstance(error, (TimeoutError, httpx.TimeoutException)):
        return HTTPException(504, "Local model timeout")
    return HTTPException(502, "Local model service error")


def create_app(settings: Settings | None = None, provider: Provider | None = None) -> FastAPI:
    settings = settings or Settings()
    limit = asyncio.Semaphore(settings.concurrency)
    metrics = Metrics()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if provider is not None:
            app.state.provider = provider
            yield
            return
        async with Ollama.connection(settings.timeout) as ollama:
            app.state.provider = ollama
            yield

    app = FastAPI(title="Local Coding Assistant", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
        return JSONResponse({"detail": "Invalid request"}, status_code=422)

    @app.middleware("http")
    async def request_id(request: Request, call_next: Any) -> Response:
        incoming = request.headers.get("x-request-id", "")
        identifier = incoming if re.fullmatch(r"[0-9a-f]{32}", incoming) else uuid.uuid4().hex
        request.state.request_id = identifier
        if request.method == "POST" and request.headers.get("origin") not in (
            None, "http://127.0.0.1:8000", "http://localhost:8000",
        ):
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
                metrics.errors += 1
                yield f"event: error\ndata: {json.dumps(upstream_error(error).detail)}\n\n"
            finally:
                limit.release()

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store"})

    @app.get("/api/v1/metrics")
    async def get_metrics() -> dict[str, Any]:
        return asdict(metrics)

    @app.get("/", response_class=HTMLResponse)
    async def dashboard() -> str:
        from eaep.monitoring.dashboard import HTML

        return HTML

    return app


app = create_app()
