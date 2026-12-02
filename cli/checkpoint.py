import hashlib
import json
import os
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from cli.language import text as tr
from uuid import uuid4


def fingerprints(values):
    return [hashlib.sha256(v).hexdigest() if v is not None else None for v in values]


@contextmanager
def checkpoint(resume_id=None):
    task_id = resume_id or uuid4().hex
    if not re.fullmatch('[0-9a-f]{32}', task_id):
        raise ValueError(tr('Неверный ID задачи', 'Invalid task ID'))
    home = Path(os.environ.get('LOCALAPPDATA') or Path.home() / '.local' / 'state') / 'PrivateAI' / 'tasks'
    home.mkdir(parents=True, mode=0o700, exist_ok=True)
    path = home / (task_id + '.sqlite3')
    if resume_id and not path.is_file(): raise ValueError(tr('Нет такой задачи', 'Task not found'))
    # Separate lock database: process death releases the OS lock without losing the last committed step.
    lock = sqlite3.connect(home / (task_id + '.lock'), timeout=0)
    try:
        try: lock.execute('BEGIN EXCLUSIVE')
        except sqlite3.OperationalError as exc: raise ValueError(tr('Задача уже открыта', 'Task already open')) from exc
        if not resume_id:
            with path.open('xb'): pass
            path.chmod(0o600)
        db = sqlite3.connect(path, check_same_thread=False)
        try:
            db.execute('CREATE TABLE IF NOT EXISTS task(id INTEGER PRIMARY KEY CHECK(id=1), data TEXT NOT NULL)')
            row = db.execute('SELECT data FROM task WHERE id=1').fetchone()
            if resume_id and row is None: raise ValueError(tr('Нет сохранённого шага', 'No saved step'))
            def save(data):
                with db:
                    db.execute('INSERT OR REPLACE INTO task VALUES(1,?)', (json.dumps(data, ensure_ascii=False),))
            yield task_id, json.loads(row[0]) if row else None, save
        finally:
            db.close()
    finally:
        lock.close()
