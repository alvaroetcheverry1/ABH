"""Estado de publicación de landings

Revision ID: 0010
Revises: 0009
"""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE experiments ADD COLUMN published_url text, "
               "ADD COLUMN published_at timestamptz;")


def downgrade() -> None:
    op.execute("ALTER TABLE experiments DROP COLUMN published_url, DROP COLUMN published_at;")
