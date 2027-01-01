"""Enlace de pago y especificación de landing por experimento

Revision ID: 0011
Revises: 0010
"""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE experiments ADD COLUMN landing_spec jsonb, "
               "ADD COLUMN checkout_url text, ADD COLUMN checkout_live boolean;")


def downgrade() -> None:
    op.execute("ALTER TABLE experiments DROP COLUMN landing_spec, DROP COLUMN checkout_url, "
               "DROP COLUMN checkout_live;")
