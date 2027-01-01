"""Propietarios (multiusuario) y espacios de negocio

Revision ID: 0014
Revises: 0013

Cada dato que pertenece a alguien lleva owner_id. Los datos de mercado públicos (fuentes, items,
señales) y las definiciones de agentes y herramientas son compartidos. Los aprendizajes
colectivos pueden ser globales (owner_id NULL) porque solo contienen patrones agregados.
"""

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

FOUNDER = "00000000-0000-0000-0000-000000000001"
OWNED = ["goals", "tasks", "opportunities", "experiments", "products", "ledger_entries",
         "llm_calls", "approvals", "memories", "artifacts", "payment_events"]

UP = f"""
CREATE TABLE owners (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name text NOT NULL,
  email text UNIQUE,
  role text NOT NULL DEFAULT 'member' CHECK (role IN ('admin','member')),
  revenue_share_pct numeric(5,2) NOT NULL DEFAULT 0 CHECK (revenue_share_pct BETWEEN 0 AND 100),
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','suspended')),
  created_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO owners (id, name, role) VALUES ('{FOUNDER}', 'Fundador', 'admin');

CREATE TABLE businesses (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id uuid NOT NULL REFERENCES owners(id) DEFAULT '{FOUNDER}',
  opportunity_id uuid REFERENCES opportunities(id),
  name text NOT NULL,
  description text NOT NULL DEFAULT '',
  business_model text,
  sector text,
  status text NOT NULL DEFAULT 'research' CHECK (status IN
    ('research','validation','development','ready_to_launch','operating','optimizing',
     'scaling','paused','closed')),
  objectives jsonb NOT NULL DEFAULT '[]',
  channels jsonb NOT NULL DEFAULT '[]',
  agents jsonb NOT NULL DEFAULT '[]',
  budget_eur numeric(12,2) NOT NULL DEFAULT 0 CHECK (budget_eur >= 0),
  closed_reason text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (owner_id, opportunity_id)
);
CREATE INDEX businesses_owner_idx ON businesses (owner_id, status);

CREATE TABLE decisions (
  id bigserial PRIMARY KEY,
  owner_id uuid NOT NULL REFERENCES owners(id) DEFAULT '{FOUNDER}',
  business_id uuid REFERENCES businesses(id),
  opportunity_id uuid REFERENCES opportunities(id),
  actor text NOT NULL,
  decision text NOT NULL,
  rationale text NOT NULL,
  evidence jsonb NOT NULL DEFAULT '{{}}',
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX decisions_business_idx ON decisions (business_id, created_at DESC);
"""
for t in OWNED:
    UP += (f"ALTER TABLE {t} ADD COLUMN owner_id uuid NOT NULL DEFAULT '{FOUNDER}' "
           f"REFERENCES owners(id);\nCREATE INDEX {t}_owner_idx ON {t} (owner_id);\n")
UP += "ALTER TABLE learnings ADD COLUMN owner_id uuid REFERENCES owners(id);\n"
UP += ("ALTER TABLE opportunities DROP CONSTRAINT opportunities_dedupe_key_key;\n"
       "ALTER TABLE opportunities ADD CONSTRAINT opportunities_owner_dedupe UNIQUE (owner_id, dedupe_key);\n")


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    down = ("ALTER TABLE opportunities DROP CONSTRAINT opportunities_owner_dedupe;"
            "ALTER TABLE opportunities ADD CONSTRAINT opportunities_dedupe_key_key UNIQUE (dedupe_key);"
            "ALTER TABLE learnings DROP COLUMN owner_id;")
    for t in OWNED:
        down += f"ALTER TABLE {t} DROP COLUMN owner_id;"
    down += "DROP TABLE IF EXISTS decisions, businesses, owners CASCADE;"
    op.execute(down)
