"""Sequenced replayable events and tool receipts for one conversation."""

import asyncio
import json
import sqlite3
from pathlib import Path
from typing import Any

from local_ai.git_tools import GitEdit


class Journal:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY, task TEXT, value TEXT);
            CREATE TABLE IF NOT EXISTS calls (task TEXT, id TEXT, value TEXT, PRIMARY KEY (task, id));
            CREATE TABLE IF NOT EXISTS undo (seq INTEGER PRIMARY KEY, session TEXT, path TEXT,
                old BLOB, expected TEXT, used INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS git_edits (session TEXT, path TEXT, baseline TEXT, current TEXT, git_index TEXT,
                PRIMARY KEY(session,path));
            CREATE TABLE IF NOT EXISTS conversations (id TEXT PRIMARY KEY, history TEXT, updated TEXT);
        """)
        self.changed = asyncio.Event()

    def emit(self, task: str, kind: str, **fields: Any) -> None:
        self.db.execute("INSERT INTO events(task,value) VALUES(?,?)", (task, json.dumps({"type": kind, **fields})))
        self.changed.set()

    def since(self, task: str, after: int) -> list[dict[str, Any]]:
        return [{"seq": seq, **json.loads(value)} for seq, value in self.db.execute(
            "SELECT seq,value FROM events WHERE task=? AND seq>? ORDER BY seq", (task, after)
        )]

    def begin(self, task: str, call: str) -> tuple[bool, dict[str, Any]]:
        cursor = self.db.execute("INSERT OR IGNORE INTO calls VALUES(?,?,NULL)", (task, call))
        if cursor.rowcount:
            return True, {}
        (stored,) = self.db.execute("SELECT value FROM calls WHERE task=? AND id=?", (task, call)).fetchone()
        return False, json.loads(stored) if stored else {"ok": False, "error": "狀態未確認，已阻止重播。"}

    def finish(self, task: str, call: str, result: dict[str, Any]) -> None:
        self.db.execute("UPDATE calls SET value=? WHERE task=? AND id=?", (json.dumps(result), task, call))

    def snapshot(self, session: str, path: Path, old: bytes | None, expected: str) -> int:
        rid = self.db.execute("INSERT INTO undo(session,path,old,expected) VALUES(?,?,?,?)",
                              (session, str(path), old, expected)).lastrowid
        assert rid is not None
        return rid

    def previous(self, session: str, path: Path) -> tuple[int, bytes | None, str] | None:
        row = self.db.execute("SELECT seq,old,expected FROM undo WHERE session=? AND path=? AND used=0 "
                              "ORDER BY seq DESC LIMIT 1", (session, str(path))).fetchone()
        return (int(row[0]), row[1], str(row[2])) if row else None

    def forget(self, revision: int) -> None:
        self.db.execute("UPDATE undo SET used=1 WHERE seq=?", (revision,))

    def git_edits(self, session: str) -> dict[Path, GitEdit]:
        return {Path(path): GitEdit(baseline, current, index) for path, baseline, current, index in self.db.execute(
            "SELECT path,baseline,current,git_index FROM git_edits WHERE session=?", (session,))}

    def save_git_edit(self, session: str, path: Path, edit: GitEdit | None) -> None:
        if edit is None:
            self.db.execute("DELETE FROM git_edits WHERE session=? AND path=?", (session, str(path)))
        else:
            self.db.execute("INSERT OR REPLACE INTO git_edits VALUES(?,?,?,?,?)",
                            (session, str(path), edit.baseline, edit.current, edit.index))

    def history(self, session: str) -> list[dict[str, Any]]:
        row = self.db.execute("SELECT history FROM conversations WHERE id=?", (session,)).fetchone()
        return list(json.loads(row[0])) if row else []

    def save_history(self, session: str, history: list[dict[str, Any]]) -> None:
        self.db.execute("INSERT OR REPLACE INTO conversations VALUES(?,?,datetime('now'))",
                        (session, json.dumps(history, ensure_ascii=False)))

    def conversations(self) -> list[dict[str, str]]:
        return [{"id": identifier, "title": str(json.loads(history)[0]["content"])[:70]}
                for identifier, history in self.db.execute("SELECT id,history FROM conversations ORDER BY updated DESC LIMIT 50")]
