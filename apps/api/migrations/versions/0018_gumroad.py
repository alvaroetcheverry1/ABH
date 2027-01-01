"""Publicación en Gumroad

Revision ID: 0018
Revises: 0017
"""

from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE products ADD COLUMN gumroad_id text UNIQUE, ADD COLUMN gumroad_url text, "
               "ADD COLUMN published_at timestamptz;")


def downgrade() -> None:
    op.execute("ALTER TABLE products DROP COLUMN gumroad_id, DROP COLUMN gumroad_url, "
               "DROP COLUMN published_at;")
