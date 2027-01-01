"""Validación de negocio y aprendizajes colectivos

Revision ID: 0004
Revises: 0003
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

UP = """
CREATE TABLE experiments (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  opportunity_id uuid NOT NULL REFERENCES opportunities(id),
  kind text NOT NULL DEFAULT 'landing_test',
  hypothesis text NOT NULL,
  criteria jsonb NOT NULL,
  status text NOT NULL DEFAULT 'running'
    CHECK (status IN ('running','validated','interest_only','failed','inconclusive')),
  spend_eur numeric(10,2) NOT NULL DEFAULT 0,
  started_at timestamptz NOT NULL DEFAULT now(),
  ended_at timestamptz
);
CREATE TABLE experiment_metrics (
  id bigserial PRIMARY KEY,
  experiment_id uuid NOT NULL REFERENCES experiments(id),
  ts timestamptz NOT NULL DEFAULT now(),
  metric text NOT NULL CHECK (metric IN ('visits','signups','checkout_starts','paid_orders',
                                         'revenue_eur')),
  value numeric(12,2) NOT NULL,
  verified boolean NOT NULL DEFAULT false
);
CREATE INDEX experiment_metrics_idx ON experiment_metrics (experiment_id, metric);

CREATE TABLE learnings (
  id bigserial PRIMARY KEY,
  kind text NOT NULL CHECK (kind IN ('success','failure','pattern')),
  category text,
  statement text NOT NULL,
  evidence jsonb NOT NULL DEFAULT '{}',
  opportunity_id uuid REFERENCES opportunities(id),
  supporting_count int NOT NULL DEFAULT 1,
  created_at timestamptz NOT NULL DEFAULT now()
);
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS learnings, experiment_metrics, experiments CASCADE;")
