import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from scripts.windows import webui_host_approval as host
from scripts.windows.task_completion import (
    approval_stopped,
    decision_from_review,
)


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
