"""Interruptores globales (kill switch)

Revision ID: 0002
Revises: 0001
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE system_flags (
          key text PRIMARY KEY,
          value jsonb NOT NULL,
          updated_at timestamptz NOT NULL DEFAULT now()
        );
        INSERT INTO system_flags (key, value) VALUES ('paused', 'false');
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS system_flags;")
