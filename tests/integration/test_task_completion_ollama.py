import os

import pytest

from scripts.windows.task_completion import review_completion

pytestmark = pytest.mark.integration


def tool(command, output='', exit_code=0):
    return {'type': 'function_call', 'status': 'completed', 'provider_data': {
        'type': 'commandExecution', 'command': command, 'status': 'completed',
        'exitCode': exit_code, 'aggregatedOutput': output,
    }}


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
    model = os.environ.get('LOCAL_AI_TEST_MODEL', 'local-codex-9b:64k')
    assert await review_completion(model, request_text, reply, tools) == expected
