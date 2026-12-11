import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from scripts.windows import webui_host_approval as host


@pytest.mark.parametrize('argv', [
    ['Start-Process', 'sample-app.exe'],
    ['powershell.exe', '-Command', "Start-Process 'Sample App'"],
])
async def test_simple_start_process_resolves_before_asking(tmp_path, monkeypatch, argv):
    monkeypatch.setenv('APPDATA', str(tmp_path))
    shortcut = tmp_path / 'Microsoft/Windows/Start Menu/Programs/Sample App.lnk'
    shortcut.parent.mkdir(parents=True)
    shortcut.touch()
    output = SimpleNamespace(approve=AsyncMock(return_value={'action': 'approve'}), text=AsyncMock())
    client = SimpleNamespace(output=output, cwd=str(tmp_path), host_declined=False, full_access=False,
                             request=AsyncMock(return_value={'exitCode': 0, 'stdout': '', 'stderr': ''}))

    result = await host.run_host_command(client, {'params': {'arguments': {'argv': argv, 'reason': 'Open the app'}}})

    assert result['success']
    approval = output.approve.await_args
    preview = json.loads(approval.args[1]['command'])
    assert preview[-1] == f"Start-Process -FilePath '{shortcut.resolve()}'"
    assert client.request.await_args.args[1]['command'] == preview
    assert approval.kwargs['timeout'] == host.APPROVAL_TIMEOUT_SECONDS
    notices = [call.args[0] for call in output.text.await_args_list]
    assert any('等待 Windows 主機核准' in notice for notice in notices)
    assert any('正在執行' in notice for notice in notices)
    assert '退出碼 0' in notices[-1]


async def test_approved_command_uses_selected_project_directory(tmp_path):
    project = tmp_path / 'some-project'
    project.mkdir()
    output = SimpleNamespace(approve=AsyncMock(return_value={'action': 'approve'}), text=AsyncMock())
    exe = str(tmp_path / 'example.exe')
    client = SimpleNamespace(output=output, cwd=str(tmp_path), host_declined=False, full_access=False, request=AsyncMock(side_effect=[
        {'exitCode': 0, 'stdout': exe}, {'exitCode': 4, 'stderr': 'Service could not start'},
    ]))
    result = await host.run_host_command(client, {'params': {'arguments': {
        'argv': ['example.exe'], 'reason': 'Start the project service', 'cwd': project.name,
    }}})

    assert not result['success']
    assert 'Service could not start' in result['contentItems'][0]['text']
    assert output.approve.await_args.args[1]['cwd'] == str(project.resolve())
    assert client.request.await_args.args[1]['cwd'] == str(project.resolve())
    assert '退出碼 4' in output.text.await_args.args[0]


@pytest.mark.parametrize(('resolution', 'label'), [
    ({'action': 'reject'}, '已拒絕核准'),
    ({'action': 'reject', 'timed_out': True}, '核准逾時'),
])
async def test_host_approval_distinguishes_decline_and_timeout(tmp_path, resolution, label):
    output = SimpleNamespace(approve=AsyncMock(return_value=resolution), text=AsyncMock())
    client = SimpleNamespace(output=output, cwd=str(tmp_path), host_declined=False, full_access=False, request=AsyncMock())

    result = await host.approve_and_execute(client, ['example.exe'], 'Example operation')

    assert not result['success']
    assert 'did not run' in result['contentItems'][0]['text']
    assert label in output.text.await_args.args[0]
    assert client.host_declined
    client.request.assert_not_awaited()


async def test_full_access_runs_directly(tmp_path):
    output = SimpleNamespace(approve=AsyncMock(), text=AsyncMock())
    client = SimpleNamespace(output=output, cwd=str(tmp_path), host_declined=False, full_access=True,
                             request=AsyncMock(return_value={'exitCode': 0, 'stdout': 'READY'}))
    result = await host.approve_and_execute(client, ['example.exe'], 'Example operation')
    assert result['success']
    output.approve.assert_not_awaited()
    assert '完整權限' in output.text.await_args_list[0].args[0]
    assert client.request.await_args.args[1]['command'] == ['example.exe']


@pytest.mark.parametrize('script', [
    "Start-Process 'Sample App'; Get-Date",
    "Start-Process 'Sample App' -Verb RunAs",
    'Start-Process "$env:APP"',
])
def test_complex_start_process_is_not_rewritten(script):
    assert host.simple_start_process_target(['powershell.exe', '-Command', script]) is None
