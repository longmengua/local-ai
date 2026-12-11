import json
import sqlite3
from contextlib import closing

from scripts.windows.webui_restart_recovery import NOTICE, finalize_interrupted_replies


def test_restart_finalizes_only_interrupted_agent_replies(tmp_path):
    path = tmp_path / 'webui.db'
    queued = {'type': 'function_call', 'status': 'queued', 'approved': True,
              'agent_resolution': {'action': 'approve'}}
    finished = {'type': 'function_call', 'status': 'completed'}
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('CREATE TABLE chat_message (id TEXT, role TEXT, done INTEGER, content TEXT, output TEXT, meta TEXT)')
        for key, done, meta in [
            ('interrupted', 0, {'task_id': 'old-task', 'agent': 'old-session'}),
            ('finished', 1, {'task_id': 'old-task', 'agent': 'finished-session'}),
            ('ordinary', 0, {'task_id': 'ordinary-task'}),
        ]:
            db.execute('INSERT INTO chat_message VALUES (?, ?, ?, ?, ?, ?)', (
                key, 'assistant', done, json.dumps('Earlier text'), json.dumps([finished, queued]), json.dumps(meta),
            ))

    assert finalize_interrupted_replies(path, lambda _: 'workspace-only') == 1
    assert finalize_interrupted_replies(path, lambda _: 'unused') == 0
    with closing(sqlite3.connect(path)) as db:
        done, content, output, meta = db.execute(
            "SELECT done, content, output, meta FROM chat_message WHERE id = 'interrupted'"
        ).fetchone()
        assert done == 1
        assert json.loads(content) == 'Earlier text\n\n' + NOTICE
        saved = json.loads(output)
        assert saved[0] == finished
        assert saved[1]['status'] == 'incomplete' and 'approved' not in saved[1]
        assert saved[1]['agent_resolution'] == {'action': 'approve'}
        assert json.loads(meta)['agent'] == 'workspace-only'
        assert 'task_id' not in json.loads(meta)
        assert dict(db.execute('SELECT id, done FROM chat_message')) == {'interrupted': 1, 'finished': 1, 'ordinary': 0}
