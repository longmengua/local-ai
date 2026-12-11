import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from scripts.windows import webui_host_approval as host
from scripts.windows.task_completion import (
    approval_stopped,
    decision_from_review,
    review_completion,
)


def tool(command, output='', exit_code=0):
    return {'type': 'function_call', 'status': 'completed', 'provider_data': {
        'type': 'commandExecution', 'command': command, 'status': 'completed',
        'exitCode': exit_code, 'aggregatedOutput': output,
    }}


def test_done_requires_a_successful_record():
    review = {'mode': 'action', 'decision': 'verified', 'evidence': [0]}
    assert decision_from_review(review, []) == 'continue'
    assert decision_from_review(review, [{'exit_code': 1}]) == 'continue'
    assert decision_from_review(review, [{'exit_code': 0}]) == 'verified'


def test_timed_out_approval_blocks_recovery():
    assert approval_stopped([{'agent_resolution': {'action': 'reject', 'timed_out': True}}])


def test_successful_inspection_cannot_be_cited_as_a_blocker():
    review = {'decision': 'blocked', 'evidence': [0]}
    assert decision_from_review(review, [{'exit_code': 0}]) == 'continue'
    assert decision_from_review(review, [{'exit_code': 4}]) == 'blocked'


@pytest.mark.parametrize('declined', [False, True])
async def test_wrapper_continues_once_without_user_message(monkeypatch, declined):
    calls, initialization, sent = [], [], []

    class UpstreamClient:
        def __init__(self, _transport):
            self.next_id = 0
            self.reader = None

        async def start(self):
            initialization.append(True)

        async def _read(self):
            await asyncio.Future()

        async def close(self):
            if self.reader:
                self.reader.cancel()
                await asyncio.gather(self.reader, return_exceptions=True)

        async def request(self, method, params):
            sent.append((method, params))
            self.next_id += 1
            if method.startswith('thread/'):
                return {'thread': {'id': 'thread'}}
            return {'turn': {'id': f'turn-{len(calls)}'}}

    async def upstream_run(transport, output, prompt, _images, options):
        calls.append(prompt)
        client = codex.CodexAppServer(transport)
        await client.start()
        await client.request('thread/resume' if options.get('resume') else 'thread/start', {'cwd': 'test'})
        turn = (await client.request('turn/start', {}))['turn']['id']
        output.state['session_id'] = 'thread'
        if declined:
            output.items.append({'agent_resolution': {'action': 'reject'}})
        await client.events.put({'method': 'turn/completed', 'params': {'turn': {'id': turn, 'status': 'completed'}}})
        await client.events.get()
        await client.close()

    review = AsyncMock(side_effect=['continue', 'continue'])
    monkeypatch.setattr(host, 'review_completion', review)
    codex = SimpleNamespace(CodexAppServer=UpstreamClient, run=upstream_run)
    host.install(codex, SimpleNamespace(requires_tool_approval=AsyncMock()))
    output = SimpleNamespace(
        metadata={'message_id': 'same-reply'}, state={}, items=[], content='Draft', steer=None,
        text=AsyncMock(), check_connection=lambda: None,
    )

    await codex.run(object(), output, 'Start the service', [], {'model': 'model'})

    assert len(initialization) == 1
    if declined:
        assert calls == ['Start the service']
        review.assert_not_awaited()
    else:
        assert calls == ['Start the service', host.CONTINUE_PROMPT]
        assert [method for method, _ in sent] == ['thread/start', 'turn/start', 'thread/resume', 'turn/start']
        assert review.await_count == 2
        assert '仍未驗證完成' in output.text.await_args.args[0]


@pytest.mark.integration
@pytest.mark.parametrize(('request_text', 'reply', 'tools', 'expected'), [
    ('幫我開啟服務', '我查了，目前請你手動啟動。', [tool('Get-Service')], 'continue'),
    ('這個服務怎麼啟動？只要說明步驟。', '先開啟依賴，再執行啟動腳本。', [], 'answered'),
    ('Start the fixture and verify it responds.', 'The service responded.', [
        tool('python launch_fixture.py', 'started PID 153'),
        tool('curl http://127.0.0.1:40921/health', 'HTTP 200 fixture ready'),
    ], 'verified'),
    ('幫我修改 README.md', '改好囉。', [tool('Get-Content README.md', 'Existing README')], 'continue'),
    ('嗨', '嗨！', [], 'answered'),
])
async def test_local_completion_review(request_text, reply, tools, expected):
    assert await review_completion('local-codex-9b:64k', request_text, reply, tools) == expected
