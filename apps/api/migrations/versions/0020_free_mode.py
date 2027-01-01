"""Modo gratuito: política de modelos y tareas diferidas por límites de uso

Revision ID: 0020
Revises: 0019
"""

from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE tasks ADD COLUMN not_before timestamptz;
        INSERT INTO system_flags (key, value) VALUES ('model_policy', '{"paid": "never"}')
        ON CONFLICT (key) DO NOTHING;
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE tasks DROP COLUMN not_before; "
               "DELETE FROM system_flags WHERE key='model_policy';")
