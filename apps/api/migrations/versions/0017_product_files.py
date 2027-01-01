"""Archivos entregables de producto y referencia de pago

Revision ID: 0017
Revises: 0016
"""

from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE products ADD COLUMN files jsonb NOT NULL DEFAULT '[]', "
               "ADD COLUMN delivery_token text UNIQUE;"
               "ALTER TABLE payment_events ADD COLUMN payment_ref text;"
               "CREATE INDEX payment_events_ref_idx ON payment_events (payment_ref);")


def downgrade() -> None:
    op.execute("ALTER TABLE payment_events DROP COLUMN payment_ref;"
               "ALTER TABLE products DROP COLUMN files, DROP COLUMN delivery_token;")
