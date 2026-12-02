import sqlite3

import pytest

from server.backup import copy_database
from server.store import database, initialize


def test_backup_and_restore(tmp_path, monkeypatch):
    original, backup, restored = [tmp_path / f'{i}.sqlite3' for i in range(3)]
    monkeypatch.setenv('PRIVATEAI_DB', str(original))
    initialize()
    with database() as db:
        db.execute("INSERT INTO users(name,password) VALUES('example','unusable')")
    copy_database(original, backup)
    with database() as db:
        db.execute('DELETE FROM users')
    copy_database(backup, restored)
    monkeypatch.setenv('PRIVATEAI_DB', str(restored))
    with database() as db:
        assert db.execute('SELECT name FROM users').fetchone()[0] == 'example'
    with pytest.raises(FileExistsError):
        copy_database(original, restored)
    invalid = tmp_path / 'bad.sqlite3'
    invalid.write_bytes(b'broken')
    with pytest.raises(sqlite3.DatabaseError):
        copy_database(invalid, tmp_path / 'result.sqlite3')
    assert not (tmp_path / 'result.sqlite3').exists()
