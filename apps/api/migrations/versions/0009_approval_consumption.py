"""Aprobaciones de un solo uso

Revision ID: 0009
Revises: 0008
"""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE approvals ADD COLUMN fingerprint text, "
               "ADD COLUMN consumed_at timestamptz;"
               "CREATE INDEX approvals_fp_idx ON approvals (fingerprint) WHERE consumed_at IS NULL;")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS approvals_fp_idx; "
               "ALTER TABLE approvals DROP COLUMN fingerprint, DROP COLUMN consumed_at;")
