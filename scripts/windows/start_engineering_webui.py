"""Run the pinned Open WebUI package with the built-in Local AI Pipe."""
import importlib
import os
import re
import secrets
import tempfile
from pathlib import Path

import httpx

from local_ai.open_webui_pipe import PIPE_ID, Pipe, identifier, model_id

MODEL_PATTERN = re.compile(re.escape(PIPE_ID) + r"\.[0-9a-f]{32}\Z")


def windows_runtime():
    # The pinned wheel creates its SSH socket directory under /tmp during import.
    # No machine is enabled here. Adapt the temporary directory for Windows.
    original = tempfile.mkdtemp

    def temporary(*args, **kwargs):
        if kwargs.get("dir") == "/tmp" and kwargs.get("prefix") == "open-webui-":
            kwargs["dir"] = None
        return original(*args, **kwargs)

    tempfile.mkdtemp = temporary
    try:
        importlib.import_module("open_webui.utils.machines.managed")
    finally:
        tempfile.mkdtemp = original


def application():
    port = int(os.environ["LOCAL_AI_WEBUI_PORT"])
    origin = f"http://127.0.0.1:{port}"
    data = Path(os.environ["LOCAL_AI_WEBUI_DATA"])
    data.mkdir(parents=True, exist_ok=True)
    key = data / ".webui_secret_key"
    if not key.exists():
        with key.open("x", encoding="ascii") as output:
            output.write(secrets.token_urlsafe(48))
    os.environ.update({
        "DATA_DIR": str(data), "WEBUI_SECRET_KEY": key.read_text(encoding="ascii").strip(),
        "CORS_ALLOW_ORIGIN": origin, "FROM_INIT_PY": "true", "WEBUI_AUTH": "true",
        "ENABLE_SIGNUP": "false", "ENABLE_PERSISTENT_CONFIG": "false",
        "ENABLE_OLLAMA_API": "false", "ENABLE_OPENAI_API": "false",
        "ENABLE_PLUGINS": "false", "ENABLE_TOOLS": "false", "ENABLE_WEB_SEARCH": "false",
        "ENABLE_AUDIT_LOGS_FILE": "false", "ENABLE_COMMUNITY_SHARING": "false",
        "ENABLE_VERSION_UPDATE_CHECK": "false", "ENABLE_TITLE_GENERATION": "false",
        "ENABLE_TAGS_GENERATION": "false", "ENABLE_FOLLOW_UP_GENERATION": "false",
        "RAG_EMBEDDING_MODEL_AUTO_UPDATE": "false", "HF_HUB_OFFLINE": "1",
    })
    windows_runtime()
    from fastapi import Depends, HTTPException, Request
    from open_webui.models.chats import Chats
    from open_webui.models.files import Files
    from open_webui.routers import openai
    from open_webui.utils import models
    from open_webui.utils.auth import get_verified_user
    from starlette.middleware.trustedhost import TrustedHostMiddleware
    from starlette.responses import JSONResponse

    functions = importlib.import_module("open_webui.functions")
    main = importlib.import_module("open_webui.main")

    async def owns_chat(user, chat):
        return await Chats.get_chat_by_id_and_user_id(chat, user) is not None

    async def attached(user, requested):
        if not isinstance(requested, list):
            return []
        remaining = 15000
        documents = []
        for row in requested[:8]:
            file_id = row.get("id") if isinstance(row, dict) else None
            if not isinstance(file_id, str):
                continue
            upload = await Files.get_file_by_id_and_user_id(file_id, user)
            if upload is None:
                continue
            text = (upload.data or {}).get("content")
            if isinstance(text, str) and text.strip():
                document = (f"{upload.filename}\n{text}")[:remaining]
                documents.append(document)
                remaining -= len(document)
            if not remaining:
                break
        return documents

    pipe = Pipe(f"http://127.0.0.1:{int(os.environ['LOCAL_AI_AGENT_PORT'])}", os.environ["LOCAL_AI_DESKTOP_ACCESS"], owns_chat, attached)
    app = main.app
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])

    async def admitted(_request, refresh=False, user=None):
        try:
            status = await pipe.discover()
        except (httpx.HTTPError, ValueError):
            # A starting or interrupted provider means the model list is empty.
            status = {"models": []}
        options = {"reasoning_effort": {"label": "Thinking", "default": "auto", "options": {
            key: {"label": label, "params": {"reasoning_effort": key}} for key, label in
            (("auto", "Auto"), ("instant", "Instant"), ("low", "Low"), ("medium", "Medium"),
             ("high", "High"), ("extra_high", "Extra High"))}}}
        current = [{
            "id": model_id(name), "name": name, "object": "model", "owned_by": "openai",
            "pipe": {"type": "pipe"}, "has_user_valves": False,
            "info": {"meta": {"capabilities": {"file_context": True, "web_search": False, "code_interpreter": False}},
                     "params": {"model_controls": options}},
        } for name in status["models"]]
        _request.app.state.MODELS = {item["id"]: item for item in current}
        return current

    async def built_in(_request, pipe_id):
        if pipe_id != PIPE_ID:
            raise HTTPException(404)
        return pipe

    # These are the pinned version's model discovery and Pipe dispatch seams.
    # No executable plugin is installed in the user's DB and previous plugin records stay intact.
    main.get_all_models = models.get_all_models = admitted
    functions.get_function_module_by_id = built_in

    async def no_tether(_user):
        return {}

    # Keep discovery's .cache interface intact and prohibit per-user provider enumeration.
    from aiocache import cached

    no_tether = cached(ttl=1)(no_tether)
    main.get_tether_models = no_tether
    async def no_tether_model(_request, _user, _model_id):
        return None

    openai.get_tether_model = main.get_tether_model = no_tether_model

    @app.middleware("http")
    async def local_policy(request: Request, next_handler):
        origin_header = request.headers.get("origin")
        if origin_header and origin_header != origin:
            return JSONResponse({"detail": "Invalid local origin"}, status_code=403)
        path = request.url.path.rstrip("/")
        forbidden = ("/ollama", "/openai", "/api/v1/machines", "/api/v1/terminals", "/api/v1/tether",
                     "/api/v1/functions", "/api/v1/tools", "/api/v1/automations")
        if any(path == prefix or path.startswith(prefix + "/") for prefix in forbidden):
            return JSONResponse({"detail": "Local AI Agent owns execution"}, status_code=403)
        if request.method == "POST" and path in {"/api/chat/completions", "/api/v1/chat/completions"}:
            try:
                payload = await request.json()
            except ValueError:
                return JSONResponse({"detail": "Invalid chat request"}, status_code=400)
            if not isinstance(payload, dict) or not MODEL_PATTERN.fullmatch(str(payload.get("model", ""))):
                return JSONResponse({"detail": "Model admission required"}, status_code=403)
            if any(payload.get(name) for name in ("tools", "tool_ids", "tool_servers", "machine_id", "terminal_id",
                                                   "tool_calls", "automation_id", "full", "direct")):
                return JSONResponse({"detail": "Local AI Agent owns tool execution and permissions"}, status_code=403)
            await admitted(request)
        return await next_handler(request)

    verified = Depends(get_verified_user)

    @app.get("/api/local-ai/status")
    async def status(user=verified):
        return (await pipe.discover())["admission"]

    @app.get("/api/local-ai/session/{chat}")
    async def conversation(chat: str, user=verified):
        if not await owns_chat(user.id, chat):
            raise HTTPException(404)
        return {"session": identifier(user.id, chat)}

    @app.get("/api/local-ai/health")
    async def health():
        return {"ready": True, "product": "Open WebUI", "integration": PIPE_ID}

    # The upstream SPA mounts "/" as its final catch-all. Register the three
    # integration routes before that mount, while leaving every upstream asset intact.
    integration = [route for route in app.router.routes if getattr(route, "path", "").startswith("/api/local-ai/")]
    app.router.routes[:] = integration + [route for route in app.router.routes if route not in integration]
    return app


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(application(), host="127.0.0.1", port=int(os.environ["LOCAL_AI_WEBUI_PORT"]), access_log=False)
