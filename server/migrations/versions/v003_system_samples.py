from alembic import op

revision = '003_system_samples'
down_revision = '002_refresh'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('''CREATE TABLE system_samples(time BIGINT PRIMARY KEY, cpu DOUBLE PRECISION NOT NULL,
        ram DOUBLE PRECISION NOT NULL, ram_available BIGINT NOT NULL, ram_total BIGINT NOT NULL,
        disk_free BIGINT NOT NULL, disk_total BIGINT NOT NULL)''')


def downgrade():
    op.drop_table('system_samples')
