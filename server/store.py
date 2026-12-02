import hashlib
import os
import secrets
import sqlite3
from contextlib import contextmanager
from getpass import getpass

from argon2 import PasswordHasher
from . import postgres

passwords = PasswordHasher()


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


@contextmanager
def database():
    if url := postgres.dsn():
        with postgres.connect(url) as db:
            yield db
        return
    db = sqlite3.connect(os.environ.get('PRIVATEAI_DB', 'privateai.sqlite3'))
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    try:
        with db:
            yield db
    finally:
        db.close()


def initialize() -> None:
    if url := postgres.dsn():
        postgres.upgrade(url)
        return
    with database() as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL,
          password TEXT NOT NULL, admin INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS sessions(hash TEXT PRIMARY KEY, owner INTEGER NOT NULL
          REFERENCES users ON DELETE CASCADE, expires INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS invites(hash TEXT PRIMARY KEY, expires INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS chats(id TEXT PRIMARY KEY, owner INTEGER NOT NULL
          REFERENCES users ON DELETE CASCADE, title TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS chats_owner ON chats(owner);
        CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, chat TEXT NOT NULL
          REFERENCES chats ON DELETE CASCADE, role TEXT NOT NULL, content TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS messages_chat ON messages(chat,id);
        CREATE TABLE IF NOT EXISTS system_samples(time INTEGER PRIMARY KEY, cpu REAL NOT NULL,
          ram REAL NOT NULL, ram_available INTEGER NOT NULL, ram_total INTEGER NOT NULL,
          disk_free INTEGER NOT NULL, disk_total INTEGER NOT NULL);
        ''')
        db.execute('BEGIN IMMEDIATE')
        if 'blocked' not in {r['name'] for r in db.execute('PRAGMA table_info(users)')}:
            db.execute('ALTER TABLE users ADD COLUMN blocked INTEGER NOT NULL DEFAULT 0')
        if 'queue_limit' not in {r['name'] for r in db.execute('PRAGMA table_info(users)')}:
            db.execute('ALTER TABLE users ADD COLUMN queue_limit INTEGER NOT NULL DEFAULT 3 CHECK(queue_limit BETWEEN 1 AND 16)')
        if 'public_id' not in {r['name'] for r in db.execute('PRAGMA table_info(sessions)')}:
            db.execute('ALTER TABLE sessions ADD COLUMN public_id TEXT')
            db.execute("ALTER TABLE sessions ADD COLUMN device TEXT NOT NULL DEFAULT 'Не указано'")
            db.execute('UPDATE sessions SET public_id=lower(hex(randomblob(16)))')
        db.execute('CREATE UNIQUE INDEX IF NOT EXISTS sessions_public ON sessions(public_id)')
        db.execute('''CREATE TABLE IF NOT EXISTS refresh_tokens(session_id TEXT PRIMARY KEY REFERENCES sessions(public_id)
            ON DELETE CASCADE, hash TEXT UNIQUE NOT NULL, expires INTEGER NOT NULL)''')
        db.execute('''CREATE TABLE IF NOT EXISTS api_keys(id TEXT PRIMARY KEY, owner INTEGER NOT NULL
            REFERENCES users ON DELETE CASCADE, hash TEXT UNIQUE NOT NULL, label TEXT NOT NULL, expires INTEGER NOT NULL)''')


if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(description='Создать локальную учётную запись администратора')
    parser.add_argument('name')
    parser.add_argument('--ensure',action='store_true',help='При наличии активного администратора завершиться без изменений')
    args = parser.parse_args()
    name = args.name
    initialize()
    with database() as db:
        if args.ensure and db.execute('SELECT 1 FROM users WHERE admin=1 AND blocked=0').fetchone():
            print('Администратор уже существует.')
            raise SystemExit(0)
    secret = getpass('Пароль (12–128 символов): ')
    if not 1 <= len(name) <= 64 or not 12 <= len(secret) <= 128:
        parser.error('Проверьте длину имени и пароля')
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        if args.ensure and db.execute('SELECT 1 FROM users WHERE admin=1 AND blocked=0').fetchone():
            raise SystemExit(0)
        if db.execute('SELECT 1 FROM users WHERE name=?',(name,)).fetchone():
            parser.error('Имя занято: существующий пароль и роль не изменены')
        db.execute('INSERT INTO users(name,password,admin) VALUES(?,?,1)', (name, passwords.hash(secret)))
    print('Администратор создан.')
