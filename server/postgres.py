"""PostgreSQL implementation of the small DB-API surface used by the HTTP routes."""
import os
from contextlib import contextmanager
from pathlib import Path

import psycopg
from alembic import command
from alembic.config import Config
from psycopg.rows import dict_row
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool


def dsn() -> str | None:
    path = os.getenv('PRIVATEAI_DATABASE_URL_FILE')
    value = Path(path).read_text('utf8').strip() if path else os.getenv('PRIVATEAI_DATABASE_URL')
    if value is None:
        return None
    if not value.startswith('postgresql://'):
        raise ValueError('PRIVATEAI_DATABASE_URL должен начинаться с postgresql://')
    return value


class Row(dict):
    def __getitem__(self, key):
        if isinstance(key, int):
            return tuple(self.values())[key]
        return super().__getitem__(key)


def row_factory(cursor):
    factory = dict_row(cursor)
    return lambda values: Row(factory(values))


class Connection:
    def __init__(self, connection):
        self.connection = connection

    @staticmethod
    def sql(statement):
        # Only application-authored SQL reaches this adapter. User data is always bound separately.
        return statement.replace('?', '%s').replace('unixepoch()', 'CAST(EXTRACT(EPOCH FROM CURRENT_TIMESTAMP) AS BIGINT)')

    def execute(self, statement, params=()):
        if statement == 'BEGIN IMMEDIATE':
            return self.connection.execute('SELECT pg_advisory_xact_lock(7843101)')
        return self.connection.execute(self.sql(statement), params)

    def executemany(self, statement, rows):
        with self.connection.cursor() as cursor:
            cursor.executemany(self.sql(statement), rows)


@contextmanager
def connect(url):
    with psycopg.connect(url, row_factory=row_factory, connect_timeout=5) as raw:
        yield Connection(raw)


def upgrade(url):
    engine = create_engine(url.replace('postgresql://', 'postgresql+psycopg://', 1), poolclass=NullPool,
                           hide_parameters=True, connect_args={'connect_timeout':5})
    config = Config()
    config.set_main_option('script_location', str(Path(__file__).with_name('migrations')))
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql('SELECT pg_advisory_xact_lock(7843101)')
            config.attributes['connection'] = connection
            command.upgrade(config, 'head')
    finally:
        engine.dispose()
