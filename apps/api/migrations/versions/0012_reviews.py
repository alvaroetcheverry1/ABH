"""Revisión cruzada de oportunidades

Revision ID: 0012
Revises: 0011
"""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE opportunity_reviews (
          id bigserial PRIMARY KEY,
          opportunity_id uuid NOT NULL REFERENCES opportunities(id),
          reviewer text NOT NULL,
          model text,
          dims jsonb NOT NULL DEFAULT '{}',
          verdict text NOT NULL CHECK (verdict IN ('pursue','watch','discard')),
          rationale text NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now()
        );
        ALTER TABLE opportunities
          ADD COLUMN review_status text NOT NULL DEFAULT 'unreviewed'
            CHECK (review_status IN ('unreviewed','agreed','disputed')),
          ADD COLUMN review_verdict text;
        """)


def downgrade() -> None:
    op.execute("ALTER TABLE opportunities DROP COLUMN review_status, DROP COLUMN review_verdict;"
               "DROP TABLE IF EXISTS opportunity_reviews;")
