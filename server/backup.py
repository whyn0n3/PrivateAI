"""Offline restore to a new file; online backup via SQLite's snapshot API."""
import argparse
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile


def copy_database(source: Path, destination: Path) -> None:
    source = source.resolve(strict=True)
    if destination.exists():
        raise FileExistsError(f'Файл уже существует: {destination}')
    with NamedTemporaryFile(dir=destination.parent, prefix='.privateai-', suffix='.sqlite3', delete=False) as f:
        temporary = Path(f.name)
    try:
        with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as src:
            with closing(sqlite3.connect(temporary)) as dst:
                src.backup(dst)
                if dst.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                    raise ValueError('Нарушена целостность SQLite')
                for table in ('users', 'sessions', 'invites', 'chats', 'messages'):
                    dst.execute(f'SELECT 1 FROM {table} LIMIT 1')
                if dst.execute('PRAGMA foreign_key_check').fetchone():
                    raise ValueError('Нарушены связи данных')
        # Atomic publication without replacing a destination created concurrently.
        os.link(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Создать проверенную копию БД в новом файле')
    parser.add_argument('source', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    try:
        copy_database(args.source, args.destination)
    except (OSError, sqlite3.Error, ValueError) as exc:
        parser.exit(1, f'Копирование не выполнено: {exc}\n')
    print('Копия готова.')
