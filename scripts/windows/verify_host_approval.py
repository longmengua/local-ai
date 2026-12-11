"""Exercise real WebUI host approvals with independently checked Windows commands."""

import argparse
import asyncio
import json
import os
import re
import shutil
import subprocess
from pathlib import Path, PureWindowsPath
from uuid import uuid4

import httpx
from verify_local_codex_webui import FIXTURE_ROOT, WEBUI, command_verified, history
from webui_host_approval import APPROVAL_METHOD, LAUNCH_TOOL, TOOL


def docker_status():
    result = subprocess.run(['docker.exe', 'desktop', 'status', '--format', 'json'],
                            check=False, capture_output=True, text=True, timeout=20)
    if result.returncode == 0:
        return json.loads(result.stdout)['Status'].lower()
    if 'Could not retrieve status. Is Docker Desktop running?' in result.stderr + result.stdout:
        processes = subprocess.run(['tasklist.exe', '/FI', 'IMAGENAME eq Docker Desktop.exe', '/NH', '/FO', 'CSV'],
                                   check=True, capture_output=True, text=True, timeout=15)
        if 'docker desktop.exe' not in processes.stdout.lower():
            return 'stopped'
    raise RuntimeError('Could not verify whether Docker Desktop was stopped')


def executable_matches(actual, name):
    if actual.lower() in {name, name + '.exe'}:
        return True
    executable = shutil.which(name + '.exe')
    return (executable and PureWindowsPath(actual).is_absolute()
            and Path(actual).resolve() == Path(executable).resolve())


def service_query(argv):
    return ([arg.lower() for arg in argv[1:]] == ['query', 'eventlog'] and executable_matches(argv[0], 'sc'))


def docker_start(argv):
    if executable_matches(argv[0], 'docker') and argv[1:3] == ['desktop', 'start']:
        flags = argv[3:]
        return not flags or (len(flags) == 2 and flags[0] == '--timeout'
                             and flags[1].isascii() and flags[1].isdecimal() and 0 < int(flags[1]) <= 85)
    if not executable_matches(argv[0], 'powershell') or argv[1:4] != ['-NoProfile', '-NonInteractive', '-Command'] or len(argv) != 5:
        return False
    for folder in (Path(os.environ['APPDATA']), Path(os.environ['ProgramData'])):
        path = folder / 'Microsoft/Windows/Start Menu/Programs/Docker Desktop.lnk'
        if path.is_file() and argv[4] == "Start-Process -FilePath '" + str(path.resolve()).replace("'", "''") + "'":
            return True
    return False


def active_docker_version():
    result = subprocess.run(['docker.exe', '--context', 'desktop-linux', 'info', '--format', '{{.ServerVersion}}'],
                            check=False, capture_output=True, text=True, timeout=10)
    return result.stdout.strip() if result.returncode == 0 else ''


def verified_request(event, workspace, validate):
    details = event.get('params') or {}
    if event.get('method') == APPROVAL_METHOD and details.get('cwd') == str(workspace):
        return validate(json.loads(details['command']))
    command = details.get('command') or ''
    # Accept the same independently checked arguments when the model uses Codex's native shell tool.
    for candidate in re.findall(r'(?i)(?:sc(?:\.exe)? query EventLog|docker(?:\.exe)? desktop start(?: --timeout \d+)?)', command):
        if validate(candidate.split()) and command_verified(event, candidate, workspace):
            return True
    return False


async def exercise(client, machine, model, prompt, validate, approve, *, mode='ask'):
    workspace = (FIXTURE_ROOT / uuid4().hex).resolve()
    workspace.mkdir(parents=True, exist_ok=False)
    user_id, reply = str(uuid4()), str(uuid4())
    message = {'id': user_id, 'role': 'user', 'content': prompt, 'childrenIds': [],
               'models': [model], 'parentId': None}
    response = await client.post('/api/chat/completions', json={
        'model': model, 'machine_id': machine, 'machine_cwd': str(workspace), 'parent_id': None,
        'id': reply, 'stream': True, 'session_id': str(uuid4()), 'messages': [message],
        'user_message': message, 'params': {'tool_approval_mode': mode},
    })
    chat = response.raise_for_status().json()['chat_id']
    saw_request = False
    try:
        for _ in range(180):
            result = (await history(client, chat)).get(reply, {})
            for item in result.get('output', []):
                if item.get('status') != 'pending':
                    continue
                event = item.get('provider_data') or {}
                details = event.get('params') or {}
                expected = not saw_request and verified_request(event, workspace, validate)
                resolution = 'approve' if expected and approve else 'reject'
                decision = await client.post(f'/api/v1/chats/{chat}/messages/{reply}/resolve', json={
                    'call_id': item['call_id'], 'action': resolution,
                })
                decision.raise_for_status()
                assert mode != 'full', 'Full access unexpectedly paused for approval'
                if not expected:
                    raise AssertionError('Rejected unexpected tool request: ' + str(details))
                saw_request = True
                print(f'PASS: {resolution} {details["command"]} from a real WebUI approval card', flush=True)
            if result.get('done'):
                assert saw_request == (mode != 'full'), 'Unexpected Windows host approval card state'
                tool_results = []
                for item in result.get('output', []):
                    data = item.get('provider_data') or {}
                    if item.get('name') == 'dynamicToolCall' and data.get('tool') in {TOOL['name'], LAUNCH_TOOL['name']}:
                        tool_results.append((data, data.get('success') is True))
                    elif item.get('name') == 'commandExecution' and verified_request({
                        'method': 'item/commandExecution/requestApproval',
                        'params': {'command': data.get('command'), 'cwd': str(workspace)},
                    }, workspace, validate):
                        tool_results.append((data, data.get('exitCode') == 0))
                assert tool_results and tool_results[-1][1] == approve, tool_results
                print('PASS: ' + ('host command returned success' if approve else 'host command was declined'),
                      flush=True)
                return tool_results[-1][0]
            await asyncio.sleep(1)
        raise TimeoutError('Windows host approval test did not complete')
    finally:
        users = {item['id'] for item in (await history(client, chat)).values() if item['role'] == 'user'}
        if users == {user_id}:
            await client.post(f'/api/tasks/chat/{chat}/stop')
            (await client.delete(f'/api/v1/chats/{chat}')).raise_for_status()


async def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('--docker-cold-start', action='store_true',
                      help='Also verify Docker Desktop starting from Stopped. The script never stops Docker.')
    options = args.parse_args()
    if options.docker_cold_start and await asyncio.to_thread(docker_status) != 'stopped':
        raise SystemExit('The cold-start check requires Docker Desktop to be stopped first.')
    machine = 'local-codex'
    async with httpx.AsyncClient(base_url=WEBUI, trust_env=False, timeout=140) as client:
        host = await client.get('/api/local-assistant/health')
        assert host.raise_for_status().json()['host_approval'], 'The native approval service is unavailable'
        auth = await client.post('/api/v1/auths/signin', json={
            'email': 'eaep-smoke@example.com', 'password': 'synthetic-check',
        })
        client.headers['Authorization'] = 'Bearer ' + auth.raise_for_status().json()['token']
        models = (await client.get('/api/models', params={'machine_id': machine})).raise_for_status().json()['data']
        model = next(item['id'] for item in models if item['id'].startswith(f'agent:{machine}:codex:'))
        if options.docker_cold_start:
            assert await asyncio.to_thread(docker_status) == 'stopped'
            await exercise(client, machine, model, '請幫我啟動 Docker Desktop。', docker_start, approve=True)
            for _ in range(40):
                version = await asyncio.to_thread(active_docker_version)
                if version:
                    break
                await asyncio.sleep(2)
            assert version and await asyncio.to_thread(docker_status) == 'running', 'Docker Desktop did not transition to Running'
            print(f'PASS: Docker Desktop started from Stopped; Linux engine {version}', flush=True)
        prompt = ('Use run_windows_host_command to check the Windows Event Log service on the host. '
                  'The exact read-only arguments are ["sc.exe", "query", "EventLog"]. Wait for approval.')
        await exercise(client, machine, model, prompt, service_query, approve=False)
        result = await exercise(client, machine, model, prompt, service_query, approve=True)
        assert 'RUNNING' in json.dumps(result).upper(), 'The actual service status was missing'
        direct = await exercise(client, machine, model, prompt.removesuffix(' Wait for approval.'),
                                service_query, approve=True, mode='full')
        assert 'RUNNING' in json.dumps(direct).upper(), 'Full access did not obtain live service status'
        print('PASS: Full access executed without a pending approval card', flush=True)


if __name__ == '__main__':
    asyncio.run(main())
