"""Connect explicit Windows host commands to Open WebUI's persisted approval cards."""

import asyncio
import contextlib
import json
import os
import re
from contextvars import ContextVar
from pathlib import Path, PureWindowsPath
from uuid import uuid4

if __package__:
    from .task_completion import (
        CONTINUE_PROMPT,
        approval_stopped,
        review_completion,
        user_request,
    )
else:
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
    ' For a request to start project services, read that project’s documented startup steps first. '
    'Check current dependencies with their own status commands on the host. Container availability '
    'cannot be determined by listing Windows services. Treat old assistant claims as unverified. '
    'A successful inspection does not start anything. Continue by requesting approval for the '
    'actual documented start command in the target project directory under the active mode, then verify readiness. '
    'Use cwd on the host tool or workdir on exec_command to select the project root. '
    'Do not switch to a different deployment plan or create a launch script on a permission error.'
)


def tool_result(success, message):
    return {'success': success, 'contentItems': [{'type': 'inputText', 'text': message}]}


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
    lookup = await client.request('command/exec', {
        'command': [powershell_path(), '-NoProfile', '-NonInteractive', '-Command',
                    ('Get-Command -Name ([WildcardPattern]::Escape($env:LOCAL_AI_LOOKUP)) -CommandType Application '
                     '-ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty Source')],
        'cwd': cwd, 'env': {'LOCAL_AI_LOOKUP': argv[0]},
        'sandboxPolicy': {'type': 'workspaceWrite'}, 'timeoutMs': 6000, 'outputBytesCap': 4096,
    })
    executable = lookup.get('stdout', '').strip()
    if lookup.get('exitCode') != 0 or not PureWindowsPath(executable).is_absolute() or '\n' in executable:
        return tool_result(False, 'That Windows executable was not found. Verify the installed CLI path. '
                           'For PowerShell cmdlets, use powershell.exe with -Command.')
    return await approve_and_execute(client, [executable, *argv[1:]], reason, cwd=cwd)


async def approve_and_execute(client, argv, reason, *, cwd=None):
    cwd = cwd or client.cwd
    # JSON makes argument boundaries and control characters visible in the approval card.
    command = json.dumps(argv, ensure_ascii=True)
    preview = {'command': command, 'cwd': cwd,
               'reason': f'Windows host access for this command only. {reason.strip()}'}
    approval = await ask_for_host_approval(client, preview, {'method': APPROVAL_METHOD, 'params': preview})
    if approval.get('action') != 'approve':
        status = 'timed out' if approval.get('timed_out') else 'was declined'
        return tool_result(False, f'Host approval {status}. The command did not run.')

    status = '完整權限，正在執行主機命令。' if approval.get('full_access') else '已允許，正在執行這條主機命令。'
    await client.output.text(f'\n\n**{status}**\n\n')
    process_id = uuid4().hex
    try:
        result = await client.request('command/exec', {
            'command': argv, 'cwd': cwd, 'processId': process_id,
            # This single approved process uses the Windows account running Codex.
            'sandboxPolicy': {'type': 'dangerFullAccess'}, 'timeoutMs': 90000, 'outputBytesCap': 16384,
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
    handlers = {TOOL['name']: run_host_command, LAUNCH_TOOL['name']: launch_application}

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
                    params['dynamicTools'] = [LAUNCH_TOOL, TOOL]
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
            if (run_state['turn_status'] != 'completed' or approval_stopped(output.items)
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
            active_run.reset(token)

    agent_output.requires_tool_approval = requires_approval
    codex.CodexAppServer = ApprovalClient
    codex.run = run
