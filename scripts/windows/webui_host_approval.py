"""Connect explicit Windows host commands to Open WebUI's persisted approval cards."""

import asyncio
import contextlib
import json
import os
import re
from contextvars import ContextVar
from hashlib import sha256
from pathlib import Path, PureWindowsPath
from uuid import uuid4

if __package__:
    from .desktop_workflow import WORKFLOW_FINISHED, WORKFLOW_INCOMPLETE, WORKFLOW_MODEL
    from .task_completion import (
        CONTINUE_PROMPT,
        approval_stopped,
        review_completion,
        user_request,
    )
else:
    from desktop_workflow import WORKFLOW_FINISHED, WORKFLOW_INCOMPLETE, WORKFLOW_MODEL
    from task_completion import (
        CONTINUE_PROMPT,
        approval_stopped,
        review_completion,
        user_request,
    )

TOOL = {
    'type': 'function',
    'name': 'run_windows_host_command',
    'description': (
        'Run one command on the Windows host using the active tool permission mode. '
        'Use for host services or commands with a verified executable, and when '
        'a needed sandbox command cannot access a host resource. Use the normal shell for '
        'workspace work. Returns the real exit code and output after approval.'
    ),
    'inputSchema': {
        'type': 'object',
        'properties': {
            'argv': {
                'type': 'array', 'items': {'type': 'string'}, 'minItems': 1, 'maxItems': 32,
                'description': 'Windows executable followed by each argument as its own string.',
            },
            'reason': {'type': 'string', 'description': 'Why this exact command needs host access.'},
            'cwd': {'type': 'string', 'description': 'Existing Windows directory for this command. Use the target project root for project commands.'},
        },
        'required': ['argv', 'reason'],
        'additionalProperties': False,
    },
}
LAUNCH_TOOL = {
    'type': 'function',
    'name': 'launch_windows_application',
    'description': (
        'Open an installed Windows desktop application by its exact Start menu display name. '
        'Finds the real shortcut before opening it. Use this for requests such '
        'as opening or starting a named application. No executable path is needed.'
    ),
    'inputSchema': {
        'type': 'object', 'properties': {'name': {'type': 'string', 'description': 'Application display name.'}},
        'required': ['name'], 'additionalProperties': False,
    },
}
COMPOSE_TOOL = {
    'type': 'function',
    'name': 'start_project_compose',
    'description': (
        'Start documented Docker Compose services in the selected project workspace. Requires the '
        'absolute repository root, the existing Compose file, and exact service names from the project docs. '
        'Checks the configuration before starting, waits for readiness, and stops on failure.'
    ),
    'inputSchema': {
        'type': 'object',
        'properties': {
            'project_root': {'type': 'string'},
            'compose_file': {'type': 'string', 'description': 'Existing path relative to the repository root.'},
            'services': {'type': 'array', 'items': {'type': 'string'}, 'minItems': 1, 'maxItems': 16},
        },
        'required': ['project_root', 'compose_file', 'services'],
        'additionalProperties': False,
    },
}
APPROVAL_METHOD = 'local/hostCommand/requestApproval'
APPROVAL_TIMEOUT_SECONDS = 600
APPROVAL_NOTICE = '\n\n**等待 Windows 主機核准**。請在下方卡片確認命令與工作目錄，再選擇核准或拒絕。\n\n'
HOST_APPROVALS = {APPROVAL_METHOD, 'item/commandExecution/requestApproval', 'item/fileChange/requestApproval'}
INSTRUCTIONS = (
    'When the user asks to open or start a named desktop application, use launch_windows_application '
    'with its display name. For host service operations use run_windows_host_command or the '
    'normal shell under the current tool permission mode. If a necessary sandbox command receives '
    'access denied, use the host tool or request native escalation before finishing the task. '
    'Prefer the installed application CLI for desktop or service management. Use the sandbox '
    'to check Get-Command and --help when the executable or subcommand is uncertain. '
    'For PowerShell cmdlets, pass powershell.exe with -NoProfile, -NonInteractive, -Command, '
    'and the exact cmdlet invocation as its own argument. Do not guess installation paths. '
    'Never claim a host operation ran without its tool result. If approval was declined or timed out, '
    'report that exact outcome and stop host commands for this turn. A rejected approval, a missing '
    'executable or a bad command is not evidence that Windows requires manual startup.'
    ' For every project service startup, first confirm the selected workspace is the intended project, '
    'read its README or documented startup instructions, and identify the existing configuration and services. '
    'If the workspace does not match, report the verified path and ask the user to select it before starting. '
    'For Docker Compose use start_project_compose, including in Full Access. Never run Compose startup '
    'through another tool or generate a substitute Compose file. Treat existing configuration and .env '
    'as read-only during a startup request. For other service managers use the documented '
    'configuration check and startup command in the verified project directory. '
    'After the first configuration or startup failure, inspect read-only status and relevant logs, report the '
    'first actionable error, and stop the startup attempt for this turn. Do not edit or delete configuration '
    'to make startup pass unless the user separately asks for that repair. '
    'Treat old assistant claims as unverified and verify readiness before claiming success.'
)


def tool_result(success, message):
    return {'success': success, 'contentItems': [{'type': 'inputText', 'text': message}]}


def compose_failure_detail(result):
    message = result['contentItems'][0]['text']
    try:
        command = json.loads(message)
    except ValueError:
        return message[:1200]
    lines = (command.get('stderr') or command.get('stdout') or '').splitlines()
    errors = [line.strip() for line in lines if re.search(r'(?i)error|failed|denied|timed out', line)]
    return ('\n'.join(errors[:3] or lines[-3:]) or f"Exit code {command.get('exitCode')}")[:1200]


def full_access(metadata):
    return (metadata.get('params') or {}).get('tool_approval_mode') == 'full'


def powershell_path():
    system_root = PureWindowsPath(os.environ.get('SystemRoot', r'C:\Windows'))
    return str(system_root / 'System32/WindowsPowerShell/v1.0/powershell.exe')


def start_menu_shortcut(name, *, allow_executable_name=False):
    exact_name = name.casefold()
    alias = None
    if allow_executable_name and name.lower().endswith('.exe'):
        alias = re.sub(r'[-_.]+', ' ', name[:-4]).strip().casefold()
    # Match shortcuts from the current user's menu first, then the shared menu.
    for env_name in ('APPDATA', 'ProgramData'):
        directory = os.environ.get(env_name)
        if not directory:
            continue
        programs = Path(directory) / 'Microsoft/Windows/Start Menu/Programs'
        links = list(programs.rglob('*.lnk'))
        matches = [link for link in links if link.stem.casefold() == exact_name]
        if not matches and alias:
            matches = [link for link in links if link.stem.casefold() == alias]
        if matches:
            return matches[0].resolve() if len(matches) == 1 else None
    return None


def simple_start_process_target(argv):
    """Recognize one literal Start-Process target without evaluating a PowerShell script."""
    executable = PureWindowsPath(argv[0]).name.casefold()
    if argv[0].casefold() == 'start-process' and (len(argv) == 2 or len(argv) == 3 and argv[1].casefold() == '-filepath'):
        return argv[-1].strip()
    if executable not in {'powershell', 'powershell.exe', 'pwsh', 'pwsh.exe'} or len(argv) < 3:
        return None
    if argv[-2].casefold() != '-command' or {arg.casefold() for arg in argv[1:-2]} - {'-noprofile', '-noninteractive'}:
        return None
    launch = re.fullmatch(
        r'''(?i)\s*Start-Process\s+(?:-FilePath\s+)?(?:'([^'\r\n]+)'|"([^"$`\r\n]+)"|([\w.-]+))\s*''', argv[-1],
    )
    return next(group for group in launch.groups() if group is not None).strip() if launch else None


async def open_shortcut(client, shortcut, *, cwd=None):
    escaped = str(shortcut).replace("'", "''")
    return await approve_and_execute(client, [powershell_path(), '-NoProfile', '-NonInteractive', '-Command',
                                             f"Start-Process -FilePath '{escaped}'"],
                                     f'Open the installed application {shortcut.stem} using its Start menu shortcut.', cwd=cwd)


async def launch_application(client, event):
    args = event['params'].get('arguments')
    name = args.get('name') if isinstance(args, dict) else None
    if not isinstance(name, str) or not name.strip() or len(name) > 150:
        return tool_result(False, 'Expected the display name of an installed Windows application.')
    if client.host_declined:
        return tool_result(False, 'A host request was declined in this turn. No application was opened.')
    shortcut = await asyncio.to_thread(start_menu_shortcut, name.strip())
    if shortcut is None:
        return tool_result(False, 'No unique Start menu shortcut matches that name. Check the application name or installed CLI.')
    return await open_shortcut(client, shortcut)


async def run_host_command(client, event):
    args = event['params'].get('arguments')
    if not isinstance(args, dict) or not {'argv', 'reason'} <= args.keys() or args.keys() - {'argv', 'reason', 'cwd'}:
        return tool_result(False, 'Expected argv and reason, with an optional cwd.')
    argv, reason = args['argv'], args['reason']
    if (not isinstance(argv, list) or not 1 <= len(argv) <= 32
            or not all(isinstance(arg, str) and '\x00' not in arg for arg in argv)
            or not argv[0].strip() or not isinstance(reason, str) or not reason.strip()
            or len(reason) > 500 or sum(map(len, argv)) > 4000):
        return tool_result(False, 'Invalid Windows command or justification.')
    if client.host_declined:
        return tool_result(False, 'A host request was declined in this turn. No command ran.')
    executable_name = PureWindowsPath(argv[0]).stem.casefold()
    is_compose = executable_name == 'docker-compose' or (executable_name == 'docker' and 'compose' in argv[1:])
    if is_compose and {'up', 'start', 'restart'}.intersection(argv[1:]):
        return tool_result(False, 'Use start_project_compose for Compose startup and its preflight checks.')
    directory = args.get('cwd', client.cwd)
    if not isinstance(directory, str) or not directory.strip():
        return tool_result(False, 'The working directory must be a non-empty Windows path.')
    try:
        cwd = str((Path(client.cwd) / directory).resolve(strict=True))
        if not Path(cwd).is_dir():
            return tool_result(False, 'The working directory is not a directory.')
    except (OSError, ValueError):
        return tool_result(False, 'The specified working directory does not exist.')
    launch_target = simple_start_process_target(argv)
    if launch_target and PureWindowsPath(launch_target).name == launch_target and '/' not in launch_target and '\\' not in launch_target:
        shortcut = await asyncio.to_thread(start_menu_shortcut, launch_target, allow_executable_name=True)
        if shortcut is not None:
            return await open_shortcut(client, shortcut, cwd=cwd)
    executable = await find_host_executable(client, argv[0], cwd)
    if not executable:
        return tool_result(False, 'That Windows executable was not found. Verify the installed CLI path. '
                           'For PowerShell cmdlets, use powershell.exe with -Command.')
    return await approve_and_execute(client, [executable, *argv[1:]], reason, cwd=cwd)


async def find_host_executable(client, name, cwd):
    lookup = await client.request('command/exec', {
        'command': [powershell_path(), '-NoProfile', '-NonInteractive', '-Command',
                    ('Get-Command -Name ([WildcardPattern]::Escape($env:LOCAL_AI_LOOKUP)) -CommandType Application '
                     '-ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty Source')],
        'cwd': cwd, 'env': {'LOCAL_AI_LOOKUP': name},
        'sandboxPolicy': {'type': 'workspaceWrite'}, 'timeoutMs': 6000, 'outputBytesCap': 4096,
    })
    executable = lookup.get('stdout', '').strip()
    if lookup.get('exitCode') != 0 or not PureWindowsPath(executable).is_absolute() or '\n' in executable:
        return None
    return executable


async def start_project_compose(client, event):
    if client.host_declined or client.run_state.get('compose_attempted'):
        return tool_result(False, 'Compose startup already stopped or ran this turn. Diagnose with read-only checks.')
    client.run_state['compose_attempted'] = True
    args = event['params'].get('arguments')
    if not isinstance(args, dict) or args.keys() != {'project_root', 'compose_file', 'services'}:
        return tool_result(False, 'Expected a project root, Compose file, and documented service names.')
    services = args['services']
    if (not isinstance(services, list) or not 1 <= len(services) <= 16
            or not all(isinstance(name, str) and re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]*', name) for name in services)
            or len(set(services)) != len(services)):
        return tool_result(False, 'Expected unique, explicit Compose service names.')
    try:
        root = Path(args['project_root'])
        if not root.is_absolute():
            raise ValueError
        root = root.resolve(strict=True)
        if root != Path(client.cwd).resolve(strict=True) or not (root / '.git').exists():
            return tool_result(False, 'The selected workspace is not the requested repository root. Select the verified project workspace.')
        config = (root / Path(args['compose_file'])).resolve(strict=True)
        if not config.is_relative_to(root) or not config.is_file() or config.suffix.lower() not in {'.yml', '.yaml'}:
            raise ValueError
        env_file = root / '.env'
        files = (config, env_file)
        fingerprints = tuple(sha256(path.read_bytes()).digest() if path.exists() else None for path in files)
    except (OSError, ValueError, TypeError, RuntimeError):
        return tool_result(False, 'Expected an existing YAML configuration inside the selected repository.')

    cwd = str(root)
    docker = await find_host_executable(client, 'docker', cwd)
    if not docker:
        return tool_result(False, 'Docker CLI is unavailable in the selected workspace.')
    compose = [docker, 'compose', '--project-directory', cwd, '-f', str(config)]
    check = await client.request('command/exec', {
        'command': [*compose, 'config', '--services'], 'cwd': cwd,
        'sandboxPolicy': {'type': 'workspaceWrite'}, 'timeoutMs': 15000, 'outputBytesCap': 4096,
    })
    if check.get('exitCode') != 0:
        error = (check.get('stderr') or check.get('stdout') or 'No details from Docker Compose.').strip()
        return tool_result(False, f'Compose validation failed in {config}. Startup skipped. {error[:1200]}')
    missing = set(services) - set(check.get('stdout', '').split())
    if missing:
        return tool_result(False, f'Compose configuration does not define: {", ".join(sorted(missing))}.')

    def config_is_unchanged():
        return (config.resolve(strict=True) == config
                and tuple(sha256(path.read_bytes()).digest() if path.exists() else None
                          for path in files) == fingerprints)

    return await approve_and_execute(
        client, [*compose, 'up', '-d', '--wait', '--wait-timeout', '65', *services],
        'Start the validated Compose services and wait for readiness.', cwd=cwd,
        validate_before_run=config_is_unchanged, timeout_ms=180000,
    )


async def approve_and_execute(client, argv, reason, *, cwd=None, validate_before_run=None, timeout_ms=90000):
    cwd = cwd or client.cwd
    # JSON makes argument boundaries and control characters visible in the approval card.
    command = json.dumps(argv, ensure_ascii=True)
    preview = {'command': command, 'cwd': cwd,
               'reason': f'Windows host access for this command only. {reason.strip()}'}
    approval = await ask_for_host_approval(client, preview, {'method': APPROVAL_METHOD, 'params': preview})
    if approval.get('action') != 'approve':
        status = 'timed out' if approval.get('timed_out') else 'was declined'
        return tool_result(False, f'Host approval {status}. The command did not run.')
    if validate_before_run is not None:
        try:
            unchanged = validate_before_run()
        except (OSError, RuntimeError):
            unchanged = False
        if not unchanged:
            return tool_result(False, 'The validated configuration changed before execution. Startup skipped.')

    status = '完整權限，正在執行主機命令。' if approval.get('full_access') else '已允許，正在執行這條主機命令。'
    await client.output.text(f'\n\n**{status}**\n\n')
    process_id = uuid4().hex
    try:
        result = await client.request('command/exec', {
            'command': argv, 'cwd': cwd, 'processId': process_id,
            # This single approved process uses the Windows account running Codex.
            'sandboxPolicy': {'type': 'dangerFullAccess'}, 'timeoutMs': timeout_ms, 'outputBytesCap': 16384,
        })
    except (asyncio.CancelledError, TimeoutError):
        with contextlib.suppress(Exception):
            await asyncio.wait_for(client.request('command/exec/terminate', {'processId': process_id}), 3)
        raise
    except ValueError as exc:
        await client.output.text('\n\n**Windows 未能執行這條主機命令。** 請查看工具結果中的錯誤。\n\n')
        return tool_result(False, f'Windows command could not run: {exc}')
    exit_code = result.get('exitCode')
    if isinstance(exit_code, int):
        await client.output.text(f'\n\n**主機命令已結束（退出碼 {exit_code}）。**\n\n')
    return tool_result(result.get('exitCode') == 0, json.dumps(result, ensure_ascii=False))


async def ask_for_host_approval(client, preview, event):
    if client.full_access:
        return {'action': 'approve', 'full_access': True}
    await client.output.text(APPROVAL_NOTICE)
    approval = await client.output.approve('agent_tool', preview, event, timeout=APPROVAL_TIMEOUT_SECONDS)
    if approval.get('action') != 'approve':
        client.host_declined = True
        label = '核准逾時' if approval.get('timed_out') else '已拒絕核准'
        await client.output.text(f'\n\n**{label}**。這條命令沒有執行。\n\n')
    return approval


def install(codex, agent_output):
    """Extend the pinned upstream client while leaving its normal chat and tool loop in charge."""
    active_run = ContextVar('current_codex_run')
    upstream_run = codex.run
    upstream_approval = agent_output.requires_tool_approval
    handlers = {
        TOOL['name']: run_host_command, LAUNCH_TOOL['name']: launch_application,
        COMPOSE_TOOL['name']: start_project_compose,
    }

    async def requires_approval(form_data, metadata, call, tool, params):
        if (call.get('provider_data') or {}).get('method') in HOST_APPROVALS:
            return not full_access(metadata)
        return await upstream_approval(form_data, metadata, call, tool, params)

    class HostEvents(asyncio.Queue):
        def __init__(self, client):
            super().__init__()
            self.client = client

        async def get(self):
            while True:
                event = await super().get()
                if isinstance(event, dict) and event.get('method') == 'thread/tokenUsage/updated':
                    params = event.get('params') or {}
                    if params.get('threadId') == self.client.thread_id and params.get('turnId') == self.client.turn_id:
                        self.client.run_state['model_context_window'] = (params.get('tokenUsage') or {}).get(
                            'modelContextWindow',
                        )
                if isinstance(event, dict) and event.get('method') == 'turn/completed':
                    turn = (event.get('params') or {}).get('turn') or {}
                    if turn.get('id') == self.client.turn_id:
                        self.client.run_state['turn_status'] = turn.get('status')
                if not isinstance(event, dict) or 'id' not in event:
                    return event
                params = event.get('params') or {}
                method = event.get('method')
                if method == 'item/commandExecution/requestApproval' and params.get('turnId') == self.client.turn_id:
                    accepted = False
                    if not self.client.host_declined:
                        approval = await ask_for_host_approval(self.client, params, event)
                        accepted = approval.get('action') == 'approve'
                    result = {'decision': 'accept' if accepted else 'decline'}
                elif method != 'item/tool/call' or params.get('tool') not in handlers:
                    return event
                elif (params.get('threadId') != self.client.thread_id
                      or params.get('turnId') != self.client.turn_id or not self.client.cwd):
                    result = tool_result(False, 'The request is outside the active Windows conversation.')
                else:
                    result = await handlers[params['tool']](self.client, event)
                await self.client.send({'id': event['id'], 'result': result})
                if (params.get('tool') == COMPOSE_TOOL['name'] and params.get('turnId') == self.client.turn_id
                        and params.get('threadId') == self.client.thread_id and not result.get('success')):
                    self.client.host_declined = True
                    detail = compose_failure_detail(result)
                    await self.client.output.text(f'\n\n**已停止啟動服務。** Docker 或啟動前檢查回報：\n\n{detail}\n\n')
                    await self.client.request('turn/interrupt', {
                        'threadId': self.client.thread_id, 'turnId': self.client.turn_id,
                    })

    class ApprovalClient(codex.CodexAppServer):
        def __init__(self, transport):
            super().__init__(transport)
            self.run_state = active_run.get()
            self.output = self.run_state['output']
            self.full_access = full_access(self.output.metadata)
            self.events = HostEvents(self)
            self.cwd = self.thread_id = self.turn_id = None
            self.host_declined = False

        async def start(self):
            if not self.run_state['initialized']:
                await super().start()
                self.run_state['initialized'] = True
                return
            # The WebUI transport stays connected until this reply is complete.
            self.next_id = self.run_state['next_id']
            self.reader = asyncio.create_task(self._read())

        async def close(self):
            self.run_state['next_id'] = self.next_id
            await super().close()

        async def request(self, method, params):
            if method in {'thread/start', 'thread/resume', 'thread/fork'}:
                self.cwd = params['cwd']
                existing = params.get('developerInstructions') or ''
                params = {**params, 'approvalPolicy': 'on-request', 'approvalsReviewer': 'user',
                          'developerInstructions': f'{existing}\n\n{INSTRUCTIONS}'.strip()}
                if self.full_access:
                    params.update(approvalPolicy='never', sandbox='danger-full-access')
                    params['developerInstructions'] += (
                        '\nThe current reply uses Full Access. Host tools execute directly in this mode. '
                        'Use the normal shell as needed, without sandbox_permissions or approval arguments.'
                    )
                else:
                    params['developerInstructions'] += (
                        '\nWhen a command needs to leave the workspace sandbox, request approval '
                        'through a host tool or exec_command with sandbox_permissions=require_escalated and a justification.'
                    )
                if method == 'thread/start':
                    params['dynamicTools'] = [LAUNCH_TOOL, TOOL, COMPOSE_TOOL]
                result = await super().request(method, params)
                self.thread_id = result['thread']['id']
                return result
            result = await super().request(method, params)
            if method == 'turn/start':
                self.turn_id = result['turn']['id']
                self.host_declined = False
            return result

    async def run(transport, output, prompt, images, options):
        run_state = {'output': output, 'initialized': False, 'next_id': 0, 'turn_status': None}
        original_message = output.metadata.get('message_id')
        token = active_run.set(run_state)
        try:
            await upstream_run(transport, output, prompt, images, options)
            output.steer = None
            # The managed turn has already verified its native results (or hit its
            # recovery limit). Do not launch another Codex turn for its report.
            if (options.get('model') == WORKFLOW_MODEL and
                    output.content.strip().startswith((WORKFLOW_FINISHED, WORKFLOW_INCOMPLETE))):
                return
            if (run_state['turn_status'] != 'completed' or run_state.get('compose_attempted') or approval_stopped(output.items)
                    or original_message != output.metadata.get('message_id')):
                return
            output.check_connection()
            request = user_request(output.metadata, prompt)
            if await review_completion(options['model'], request, output.content, output.items) != 'continue':
                return

            output.check_connection()
            # Keep the actual tool events and approval records. Replace the unfinished conclusion.
            if output.items and output.items[-1].get('type') == 'message':
                output.items.pop()
                output.content = '\n\n'.join(
                    part['text'] for item in output.items if item.get('type') == 'message'
                    for part in item.get('content', []) if part.get('type') == 'output_text'
                )
            await output.text('\n\n**任務還有步驟未完成，我會在原對話繼續執行或驗證。**\n\n')
            run_state['turn_status'] = None
            await upstream_run(transport, output, CONTINUE_PROMPT, [], {
                **options, 'resume': output.state['session_id'], 'resume_at': None, 'fork': False,
            })
            output.steer = None
            if run_state['turn_status'] == 'completed' and not approval_stopped(output.items):
                decision = await review_completion(options['model'], request, output.content, output.items)
                if decision in {None, 'continue', 'blocked'}:
                    await output.text('\n\n**這項任務仍未驗證完成。** 請以工具紀錄中的執行結果為準。\n\n')
        finally:
            context_window = run_state.get('model_context_window')
            if type(context_window) is int and context_window > 0 and output.usage:
                output.usage['model_context_window'] = context_window
            active_run.reset(token)

    agent_output.requires_tool_approval = requires_approval
    codex.CodexAppServer = ApprovalClient
    codex.run = run
