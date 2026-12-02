from alembic import op

revision = '002_refresh'
down_revision = '001_accounts'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('''CREATE TABLE refresh_tokens(session_id TEXT PRIMARY KEY REFERENCES sessions(public_id)
        ON DELETE CASCADE, hash TEXT UNIQUE NOT NULL, expires BIGINT NOT NULL)''')


def downgrade():
    raise RuntimeError('Восстановите совместимую резервную копию в новую БД')
