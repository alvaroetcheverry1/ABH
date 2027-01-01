"""Política de reinversión del presupuesto

Revision ID: 0007
Revises: 0006
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """INSERT INTO system_flags (key, value)
           VALUES ('reinvestment', '{"pct": 0.5, "max_cap_eur": 300}')
           ON CONFLICT (key) DO NOTHING;""")


def downgrade() -> None:
    op.execute("DELETE FROM system_flags WHERE key='reinvestment';")
