"""Start the local Open WebUI app independently of Docker Desktop."""

import html
import importlib
import os
import secrets
import tempfile
from pathlib import Path
from typing import Annotated

from webui_host_approval import install
from webui_restart_recovery import finalize_interrupted_replies

# Compiler output from the pinned Open WebUI 0.13.5 wheel. Keep the original
# Svelte permission callback and state, including browser approvals and chat settings.
COMPOSER_CHUNK = '/_app/immutable/chunks/B1EqPYAs.js'
RESPONSE_CHUNK = '/_app/immutable/chunks/xn_Ygmoa.js'
USAGE_BINDING = 'N(kt,e(Qt))}),l(ht,oa)},Ma=Wt'
USAGE_BINDING_WITH_SUMMARY = (
    'N(kt,e(Qt)),window.localAIUsage?.(Ut,e(n).usage)}),l(ht,oa)},Ma=Wt'
)
LEFT_CONTROLS = (
    '<div class="ml-1 self-end flex items-center"><!> <div aria-hidden="true" '
    'class="flex self-center w-[0.0625rem] h-4 mx-1 bg-base-200/50 dark:bg-base-800/50 shrink-0"></div> <!>'
)
PERMISSION_CONTROL = (
    '<span hidden style="position:relative;margin-inline-start:.25rem">'
    '<select data-local-ai-tool-permissions '
    'class="cursor-pointer rounded-md border border-base-200 dark:border-base-700 bg-transparent text-sm" '
    'style="appearance:none;background-image:none;box-sizing:border-box;height:1.875rem;'
    'max-width:9.5rem;padding-inline:.55rem 1.45rem"></select>'
    '<span aria-hidden="true" style="position:absolute;inset-inline-end:.6rem;top:50%;'
    'width:.35rem;height:.35rem;border:solid currentColor;border-width:0 1.5px 1.5px 0;'
    'transform:translateY(-70%) rotate(45deg);pointer-events:none"></span></span>'
)
LEFT_CONTROL_BINDINGS = 's(wi);var R=i(wi,2)'
PERMISSION_BINDINGS = '''const permissionWrapper=i(ol),permission=n(permissionWrapper);
s(permissionWrapper);
S("change",permission,()=>vt()(permission.value));
f(()=>window.localAIComposer?.updatePermissions(permission,c()?.features,Tt(),(label)=>m().t(label)));
'''


def composer_source(source: str) -> str:
    nested_permission = 'e(L)&&Ee(st)'
    if any(source.count(anchor) != 1 for anchor in (LEFT_CONTROLS, LEFT_CONTROL_BINDINGS, nested_permission)):
        raise ValueError('Unexpected Open WebUI composer revision')
    # The permission control is a sibling of InputMenu, outside the + trigger.
    return (source.replace(LEFT_CONTROLS, LEFT_CONTROLS + PERMISSION_CONTROL)
            .replace(LEFT_CONTROL_BINDINGS, PERMISSION_BINDINGS + LEFT_CONTROL_BINDINGS)
            .replace(nested_permission, 'e(L)&&!window.localAIComposer&&Ee(st)'))


def response_source(source: str) -> str:
    if source.count(USAGE_BINDING) != 1:
        raise ValueError('Unexpected Open WebUI response component revision')
    return source.replace(USAGE_BINDING, USAGE_BINDING_WITH_SUMMARY)


def localize_reasoning_controls(discovery):
    upstream = discovery.model_controls

    def controls(model):
        result = upstream(model)
        if 'reasoning_effort' in result:
            control = result['reasoning_effort']
            control['label'] = '推理強度'
            for preset in model.get('supportedReasoningEfforts', []):
                label = preset.get('description')
                if label in {'關閉', '開啟', '極低', '低', '中', '高', '極高', '最高'}:
                    control['options'][preset['reasoningEffort']]['label'] = label
        return result

    discovery.model_controls = controls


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
    from fastapi import Depends, Request
    from fastapi.routing import APIRoute
    from open_webui.env import FRONTEND_BUILD_DIR
    from open_webui.utils.agents import codex, output
    from starlette.middleware.trustedhost import TrustedHostMiddleware
    from starlette.responses import FileResponse, HTMLResponse, JSONResponse, Response
    from starlette.routing import Route

    load_windows_machine_routes()
    from open_webui.utils.agents import discovery

    install(codex, output)
    localize_reasoning_controls(discovery)
    from open_webui.main import app, get_models
    from open_webui.models.chats import Chats
    from open_webui.models.users import UserModel
    from open_webui.utils.auth import create_token, decode_token, get_verified_user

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
    model = html.escape(os.environ.get('LOCAL_AI_DEFAULT_MODEL', ''), quote=True)
    index = (FRONTEND_BUILD_DIR / 'index.html').read_text(encoding='utf-8')
    chat_only = '1' if os.environ.get('LOCAL_AI_WEB_CHAT_ONLY') == '1' else '0'
    script = (f'<script src="/open-webui-agent-default.js" data-machine="{machine}" '
              f'data-chat-only="{chat_only}" data-model="{model}"></script>')
    index = index.replace('<head>', '<head>' + script, 1)

    async def home(_request):
        return HTMLResponse(index, headers={'Cache-Control': 'no-store'})

    async def default_machine(_request):
        return FileResponse(root / 'deployment' / 'open-webui-agent-default.js', media_type='text/javascript',
                            headers={'Cache-Control': 'no-store'})

    async def ready(_request):
        return JSONResponse({'status': True, 'host_approval': True})

    routes = [
        Route('/api/local-ai/health', ready),
        Route('/open-webui-agent-default.js', default_machine),
        Route('/', home), Route('/c/{chat_id}', home),
    ]
    agent_model = os.environ.get('LOCAL_AI_WEB_AGENT_MODEL', '')
    if agent_model:
        default_machine_id = os.environ.get('LOCAL_AI_DEFAULT_MACHINE', '')
        agent_model_id = os.environ.get('LOCAL_AI_DEFAULT_MODEL', '')

        async def desktop_models(
            request: Request,
            user: Annotated[UserModel, Depends(get_verified_user)],
            refresh: bool = False,
            machine_id: str | None = None,
            terminal_id: str | None = None,
            chat_id: str | None = None,
            cwd: str | None = None,
        ):
            machine_id = machine_id or terminal_id
            if not machine_id and not chat_id:
                machine_id = default_machine_id
            response = await get_models(request, refresh, machine_id, None, chat_id, cwd, user)
            if machine_id == default_machine_id:
                chat = await Chats.get_chat_by_id_and_user_id(chat_id, user.id) if chat_id else None
                saved_models = (chat.chat.get('models') or []) if chat else []
                use_legacy_model = agent_model in saved_models and agent_model_id not in saved_models
                return desktop_model_choices(response, agent_model, agent_model_id, use_legacy_model)
            return response

        routes.insert(0, APIRoute('/api/models', desktop_models, methods=['GET']))

    def patched_script(source):
        async def send(_request):
            return Response(source, media_type='text/javascript', headers={'Cache-Control': 'no-store'})
        return send

    for chunk, patch in ((COMPOSER_CHUNK, composer_source), (RESPONSE_CHUNK, response_source)):
        try:
            source = patch((FRONTEND_BUILD_DIR / chunk.lstrip('/')).read_text(encoding='utf-8'))
        except (FileNotFoundError, ValueError) as error:
            print(f'Open WebUI customization unavailable for {chunk}: {error}', flush=True)
        else:
            routes.insert(0, Route(chunk, patched_script(source)))
    app.router.routes[0:0] = routes
    uvicorn.run(app, host='127.0.0.1', port=port, access_log=False, loop='none')


def desktop_model_choices(response, model_id, agent_id, use_legacy_model):
    models = response['data']
    model_ids = {model['id'] for model in models}
    if agent_id not in model_ids:
        return response
    # Existing direct chats retain their original provider. Other chats prefer the Codex entry.
    hidden_id = agent_id if use_legacy_model and model_id in model_ids else model_id
    return {
        **response,
        'data': [
            {**model, 'name': model_id} if model['id'] == agent_id else model
            for model in models if model['id'] != hidden_id
        ],
    }


if __name__ == '__main__':
    main()
