"""Capital requerido por oportunidad

Revision ID: 0005
Revises: 0004
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE opportunities ADD COLUMN capital_required_eur numeric(14,2) "
        "NOT NULL DEFAULT 0 CHECK (capital_required_eur >= 0), "
        "ADD COLUMN capital_note text;")


def downgrade() -> None:
    op.execute("ALTER TABLE opportunities DROP COLUMN capital_required_eur, "
               "DROP COLUMN capital_note;")
