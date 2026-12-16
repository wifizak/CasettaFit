"""Add ops_counters, the Casetta Ops event counts

Written by hand (see CLAUDE.md "Migrations"). The table is the one the Casetta app contract
defines, created from its own DDL so it is the same in every app.

Revision ID: a1c3e5f7b9d2
Revises: 648f70b60547
Create Date: 2026-12-16

"""
from alembic import op

from app.casetta_ops import OPS_COUNTERS_DDL


# revision identifiers, used by Alembic.
revision = 'a1c3e5f7b9d2'
down_revision = '648f70b60547'
branch_labels = None
depends_on = None


def upgrade():
    # CREATE TABLE IF NOT EXISTS ops_counters (event TEXT PRIMARY KEY, total INTEGER NOT NULL)
    op.execute(OPS_COUNTERS_DDL)


def downgrade():
    op.execute('DROP TABLE IF EXISTS ops_counters')
