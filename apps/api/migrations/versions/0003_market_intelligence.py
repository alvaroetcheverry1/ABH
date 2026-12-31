"""Inteligencia de mercado: fuentes, items, señales, oportunidades y puntuaciones

Revision ID: 0003
Revises: 0002
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

UP = """
CREATE TABLE sources (
  id text PRIMARY KEY,
  kind text NOT NULL,
  config jsonb NOT NULL DEFAULT '{}',
  frequency_minutes int NOT NULL DEFAULT 360 CHECK (frequency_minutes > 0),
  reliability numeric(3,2) NOT NULL DEFAULT 0.5 CHECK (reliability BETWEEN 0 AND 1),
  enabled boolean NOT NULL DEFAULT true,
  terms_notes text,
  last_run_at timestamptz,
  last_status text
);

CREATE TABLE raw_items (
  id bigserial PRIMARY KEY,
  source_id text NOT NULL REFERENCES sources(id),
  external_id text NOT NULL,
  url text,
  title text NOT NULL,
  content text,
  metadata jsonb NOT NULL DEFAULT '{}',
  collected_at timestamptz NOT NULL DEFAULT now(),
  published_at timestamptz,
  content_hash text NOT NULL,
  reliability numeric(3,2) NOT NULL,
  ai_generated boolean NOT NULL DEFAULT false,
  analyzed_hash text,
  UNIQUE (source_id, external_id)
);
CREATE INDEX raw_items_collected_idx ON raw_items (collected_at DESC);

CREATE TABLE signals (
  id bigserial PRIMARY KEY,
  item_id bigint REFERENCES raw_items(id),
  kind text NOT NULL CHECK (kind IN ('trend','pain','tech','competitor','product','news')),
  topic text NOT NULL,
  strength numeric(5,2) NOT NULL CHECK (strength BETWEEN 0 AND 100),
  classification text CHECK (classification IN
    ('isolated','emerging','consolidated','fad','structural','saturated','niche')),
  evidence jsonb NOT NULL DEFAULT '{}',
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX signals_topic_idx ON signals (topic, created_at DESC);

CREATE TABLE opportunities (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  title text NOT NULL,
  summary text NOT NULL DEFAULT '',
  category text,
  status text NOT NULL DEFAULT 'detected' CHECK (status IN
    ('detected','research','analysis','validation','approved','development',
     'launch','operating','scaled','discarded')),
  dedupe_key text NOT NULL UNIQUE,
  signal_ids bigint[] NOT NULL DEFAULT '{}',
  score numeric(5,2),
  confidence numeric(4,3),
  rank_value numeric(6,2),
  discard_reason text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX opportunities_rank_idx ON opportunities (status, rank_value DESC);

CREATE TABLE opportunity_scores (
  opportunity_id uuid NOT NULL REFERENCES opportunities(id),
  dimension text NOT NULL,
  value numeric(5,2) NOT NULL CHECK (value BETWEEN 0 AND 100),
  confidence text NOT NULL CHECK (confidence IN ('verified','estimate','hypothesis')),
  evidence jsonb NOT NULL DEFAULT '[]',
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (opportunity_id, dimension)
);
"""

DOWN = """
DROP TABLE IF EXISTS opportunity_scores, opportunities, signals, raw_items, sources CASCADE;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)
