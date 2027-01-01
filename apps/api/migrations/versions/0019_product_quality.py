"""Producción editorial: especificación, capítulos y revisión de calidad

Revision ID: 0019
Revises: 0018
"""

from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None

UP = """
ALTER TABLE products
  ADD COLUMN spec jsonb,
  ADD COLUMN quality jsonb,
  ADD COLUMN quality_status text NOT NULL DEFAULT 'pending'
    CHECK (quality_status IN ('pending','in_review','approved','rejected')),
  ADD COLUMN review_rounds int NOT NULL DEFAULT 0;

CREATE TABLE product_chapters (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  product_id uuid NOT NULL REFERENCES products(id),
  idx int NOT NULL,
  title text NOT NULL,
  brief text NOT NULL,
  target_words int NOT NULL CHECK (target_words BETWEEN 300 and 4000),
  must_include jsonb NOT NULL DEFAULT '[]',
  body text,
  words int NOT NULL DEFAULT 0,
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','written','revise')),
  revision_notes text,
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (product_id, idx)
);
ALTER TABLE product_chapters ENABLE ROW LEVEL SECURITY;
CREATE POLICY product_chapters_isolation ON product_chapters TO abe_app
  USING (EXISTS (SELECT 1 FROM products p WHERE p.id = product_id))
  WITH CHECK (EXISTS (SELECT 1 FROM products p WHERE p.id = product_id));
GRANT SELECT, INSERT, UPDATE ON product_chapters TO abe_app;

-- Productos anteriores sin revisión: no se pueden vender hasta pasar el nuevo control.
UPDATE products SET quality_status = 'pending';
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS product_chapters; ALTER TABLE products DROP COLUMN spec, "
               "DROP COLUMN quality, DROP COLUMN quality_status, DROP COLUMN review_rounds;")
