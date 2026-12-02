"""Copy a consistent SQLite snapshot into an EMPTY migrated PostgreSQL database."""
import argparse
import sqlite3
from contextlib import closing
from pathlib import Path

from .postgres import connect, dsn, upgrade

TABLES = {
    'users': 'id,name,password,admin,blocked,queue_limit',
    'sessions': 'hash,owner,expires,public_id,device',
    'invites': 'hash,expires',
    'chats': 'rowid,id,owner,title',
    'messages': 'id,chat,role,content',
    'api_keys': 'rowid,id,owner,hash,label,expires',
    'refresh_tokens':'session_id,hash,expires',
    'system_samples':'time,cpu,ram,ram_available,ram_total,disk_free,disk_total',
}


def transfer(source: Path, url: str) -> dict[str, int]:
    upgrade(url)
    counts = {}
    with closing(sqlite3.connect(source.resolve(strict=True).as_uri() + '?mode=ro', uri=True)) as src, connect(url) as dst:
        src.execute('BEGIN')
        if src.execute('PRAGMA integrity_check').fetchone() != ('ok',) or src.execute('PRAGMA foreign_key_check').fetchone():
            raise ValueError('Источник не прошёл проверку целостности')
        dst.execute('LOCK TABLE ' + ','.join(TABLES) + ' IN ACCESS EXCLUSIVE MODE')
        for table in TABLES:
            if dst.execute(f'SELECT 1 FROM {table} LIMIT 1').fetchone():
                raise ValueError('Целевая база не пуста: импорт отменён')
        for table, columns in TABLES.items():
            if table in ('refresh_tokens', 'system_samples') and not src.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
                counts[table] = 0
                continue
            names = columns.split(',')
            rows = src.execute(f'SELECT {columns} FROM {table}')
            counts[table] = 0
            while batch := rows.fetchmany(256):
                dst.executemany(f'INSERT INTO {table}({columns}) VALUES({",".join("?" for _ in names)})',batch)
                counts[table] += len(batch)
            if dst.execute(f'SELECT count(*) FROM {table}').fetchone()[0] != counts[table]:
                raise ValueError('Неполный перенос: ' + table)
        for table, col in [('users','id'),('messages','id'),('chats','rowid'),('api_keys','rowid')]:
            # RESTART is transactional, unlike setval().
            following = max(1, dst.execute(f'SELECT COALESCE(MAX({col}),0)+1 FROM {table}').fetchone()[0])
            dst.execute(f'ALTER TABLE {table} ALTER COLUMN {col} RESTART WITH {int(following)}')
    return counts


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Импорт проверенной SQLite в пустую PostgreSQL')
    parser.add_argument('source',type=Path)
    args = parser.parse_args()
    url = dsn()
    if not url: parser.error('Укажите PRIVATEAI_DATABASE_URL_FILE или PRIVATEAI_DATABASE_URL')
    print(transfer(args.source,url))
