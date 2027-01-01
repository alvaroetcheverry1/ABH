"""Productos

Revision ID: 0006
Revises: 0005
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE products (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          opportunity_id uuid REFERENCES opportunities(id),
          business_id uuid,
          title text NOT NULL,
          kind text NOT NULL CHECK (kind IN ('template','guide','ebook','course','software','other')),
          locale text NOT NULL DEFAULT 'en',
          price_eur numeric(10,2) NOT NULL CHECK (price_eur >= 0),
          status text NOT NULL DEFAULT 'draft'
            CHECK (status IN ('draft','review','ready','published','retired')),
          description text NOT NULL DEFAULT '',
          artifact_ids uuid[] NOT NULL DEFAULT '{}',
          ai_disclosure boolean NOT NULL DEFAULT true,
          created_at timestamptz NOT NULL DEFAULT now()
        );
        ALTER TABLE experiments ADD COLUMN product_id uuid REFERENCES products(id),
          ADD COLUMN landing_path text;
        """)


def downgrade() -> None:
    op.execute("ALTER TABLE experiments DROP COLUMN product_id, DROP COLUMN landing_path;"
               "DROP TABLE IF EXISTS products;")
