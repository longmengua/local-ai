"""Finalize interrupted agent replies before the single local WebUI instance serves requests."""

import json
import sqlite3
import time
from contextlib import closing

NOTICE = '這則回覆在本地 AI 重啟時中斷。未完成的工具呼叫不會自動重執行，可以在本對話繼續。'
ACTIVE_STATES = {'pending', 'queued', 'requires_approval', 'in_progress'}


def finalize_interrupted_replies(database, reset_agent_session):
    """Keep the transcript and clear wait states that belonged to the old process."""
    if not database.is_file():
        return 0
    with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=rw', uri=True)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        rows = db.execute(
            "SELECT id, content, output, meta FROM chat_message WHERE role = 'assistant' AND done = 0"
        ).fetchall()
        updated = 0
        for message_id, raw_content, raw_output, raw_meta in rows:
            meta = json.loads(raw_meta or 'null')
            if not isinstance(meta, dict) or not isinstance(meta.get('agent'), str) or not meta.get('task_id'):
                continue
            content = json.loads(raw_content or 'null') or ''
            output = json.loads(raw_output or 'null') or []
            if not isinstance(content, str) or not isinstance(output, list):
                continue
            for item in output:
                if not isinstance(item, dict) or item.get('status') not in ACTIVE_STATES:
                    continue
                item['status'] = 'incomplete' if item.get('type') == 'function_call' else 'completed'
                item.pop('approved', None)
            output.append({
                'type': 'message', 'id': f'{message_id}-interrupted', 'role': 'assistant',
                'status': 'completed', 'content': [{'type': 'output_text', 'text': NOTICE}],
            })
            meta.pop('task_id')
            meta['response_ended_at'] = time.time()
            session = reset_agent_session(meta.pop('agent'))
            if session:
                meta['agent'] = session
            db.execute(
                'UPDATE chat_message SET done = 1, content = ?, output = ?, meta = ? WHERE id = ? AND done = 0',
                (json.dumps(f'{content}\n\n{NOTICE}'.strip(), ensure_ascii=False),
                 json.dumps(output, ensure_ascii=False), json.dumps(meta), message_id),
            )
            updated += 1
        return updated
