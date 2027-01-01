"""Eventos de pago (idempotentes) sin datos personales

Revision ID: 0008
Revises: 0007
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE payment_events (
          id bigserial PRIMARY KEY,
          provider text NOT NULL,
          event_id text NOT NULL,
          event_name text NOT NULL,
          experiment_id uuid,
          amount_eur numeric(12,4),
          received_at timestamptz NOT NULL DEFAULT now(),
          UNIQUE (provider, event_id, event_name)
        );
        """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS payment_events;")
