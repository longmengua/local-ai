"""Start the local Open WebUI app independently of Docker Desktop."""

import html
import importlib
import os
import secrets
import tempfile
from pathlib import Path

from webui_host_approval import install
from webui_restart_recovery import finalize_interrupted_replies


def load_windows_machine_routes():
    # Upstream 0.13.5 initializes its SSH socket directory under /tmp on import.
    # Our local machine uses loopback HTTP. Let the imported module use Windows TEMP.
    create_temp_dir = tempfile.mkdtemp

    def windows_temp_dir(*args, **kwargs):
        if kwargs.get('dir') == '/tmp' and kwargs.get('prefix') == 'open-webui-':
            kwargs['dir'] = None
        return create_temp_dir(*args, **kwargs)

    tempfile.mkdtemp = windows_temp_dir
    try:
        importlib.import_module('open_webui.utils.machines.managed')
    finally:
        tempfile.mkdtemp = create_temp_dir


def main():
    # Set the data path and signing key before importing the web app.
    root = Path(__file__).resolve().parents[2]
    data_dir = root / '.runtime' / 'open-webui-data'
    data_dir.mkdir(parents=True, exist_ok=True)
    key = data_dir / '.webui_secret_key'
    if not key.exists():
        key.write_text(secrets.token_urlsafe(32), encoding='ascii')
    os.environ['DATA_DIR'] = str(data_dir)
    os.environ['WEBUI_SECRET_KEY'] = key.read_text(encoding='ascii').strip()
    port = int(os.environ.get('LOCAL_AI_WEB_PORT', '3000'))
    os.environ['CORS_ALLOW_ORIGIN'] = f'http://localhost:{port};http://127.0.0.1:{port}'
    # Use the wheel's packaged frontend and Windows event loop, as the upstream CLI does.
    os.environ['FROM_INIT_PY'] = 'true'

    import uvicorn
    from open_webui.env import FRONTEND_BUILD_DIR
    from open_webui.utils.agents import codex, output
    from starlette.middleware.trustedhost import TrustedHostMiddleware
    from starlette.responses import FileResponse, HTMLResponse, JSONResponse
    from starlette.routing import Route

    install(codex, output)
    load_windows_machine_routes()
    from open_webui.main import app
    from open_webui.utils.auth import create_token, decode_token

    def reset_agent_session(token):
        state = decode_token(token)
        if not state or state.get('typ') != 'agent_session':
            return None
        # Retain the machine and workspace so WebUI can start from the visible
        # transcript in this chat, without resuming the interrupted native turn.
        return create_token({key: value for key, value in state.items() if key not in {'session_id', 'turn'}})

    recovered = finalize_interrupted_replies(data_dir / 'webui.db', reset_agent_session)
    if recovered:
        print(f'Finalized {recovered} interrupted local agent replies.', flush=True)

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=['localhost', '127.0.0.1'])

    machine = html.escape(os.environ.get('LOCAL_AI_DEFAULT_MACHINE', ''), quote=True)
    index = (FRONTEND_BUILD_DIR / 'index.html').read_text(encoding='utf-8')
    script = '<script src="/open-webui-agent-default.js" data-machine="' + machine + '"></script>'
    if machine:
        index = index.replace('<head>', '<head>' + script, 1)

    async def home(_request):
        return HTMLResponse(index)

    async def default_machine(_request):
        return FileResponse(root / 'deployment' / 'open-webui-agent-default.js', media_type='text/javascript')

    async def ready(_request):
        return JSONResponse({'status': True, 'host_approval': True})

    app.router.routes[0:0] = [
        Route('/api/local-assistant/health', ready),
        Route('/open-webui-agent-default.js', default_machine),
        Route('/', home), Route('/c/{chat_id}', home),
    ]
    uvicorn.run(app, host='127.0.0.1', port=port, access_log=False, loop='none')


if __name__ == '__main__':
    main()
