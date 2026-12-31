"""Esquema del núcleo (Fase 1)

Revision ID: 0001
Revises:
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

UP = """
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE agents (
  id text PRIMARY KEY,
  department text NOT NULL,
  enabled boolean NOT NULL DEFAULT true,
  current_version int NOT NULL DEFAULT 1
);
CREATE TABLE agent_versions (
  agent_id text NOT NULL REFERENCES agents(id),
  version int NOT NULL,
  manifest jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (agent_id, version)
);

CREATE TABLE goals (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  business_id uuid,
  origin text NOT NULL CHECK (origin IN ('user','ceo','scheduler')),
  statement text NOT NULL,
  success_criteria jsonb NOT NULL DEFAULT '{}',
  budget_eur numeric(10,2) NOT NULL DEFAULT 0 CHECK (budget_eur >= 0),
  status text NOT NULL DEFAULT 'active'
    CHECK (status IN ('active','done','failed','cancelled')),
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE tasks (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  goal_id uuid NOT NULL REFERENCES goals(id),
  parent_task_id uuid REFERENCES tasks(id),
  type text NOT NULL,
  agent_id text REFERENCES agents(id),
  input jsonb NOT NULL DEFAULT '{}',
  output jsonb,
  status text NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending','ready','running','awaiting_approval',
                      'done','failed','cancelled')),
  idempotency_key text NOT NULL UNIQUE,
  lease_until timestamptz,
  attempts int NOT NULL DEFAULT 0,
  max_attempts int NOT NULL DEFAULT 3,
  budget_eur numeric(10,4) NOT NULL DEFAULT 0 CHECK (budget_eur >= 0),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX tasks_status_idx ON tasks (status, lease_until);
CREATE INDEX tasks_goal_idx ON tasks (goal_id);

CREATE TABLE task_dependencies (
  task_id uuid NOT NULL REFERENCES tasks(id),
  depends_on uuid NOT NULL REFERENCES tasks(id),
  PRIMARY KEY (task_id, depends_on),
  CHECK (task_id <> depends_on)
);

CREATE TABLE events (
  id bigserial PRIMARY KEY,
  ts timestamptz NOT NULL DEFAULT now(),
  kind text NOT NULL,
  actor text NOT NULL,
  business_id uuid,
  goal_id uuid,
  task_id uuid,
  payload jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX events_ts_idx ON events (ts DESC);
CREATE INDEX events_task_idx ON events (task_id);

CREATE TABLE audit_log (
  id bigserial PRIMARY KEY,
  ts timestamptz NOT NULL DEFAULT now(),
  actor text NOT NULL,
  tool text NOT NULL,
  action text NOT NULL,
  decision text NOT NULL CHECK (decision IN ('allowed','denied','needs_approval')),
  rule_id uuid,
  input_redacted jsonb,
  output_redacted jsonb,
  prev_hash text,
  hash text
);
CREATE INDEX audit_ts_idx ON audit_log (ts DESC);

-- Registros de solo inserción
CREATE FUNCTION forbid_mutation() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'La tabla % es de solo inserción', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER events_append_only BEFORE UPDATE OR DELETE ON events
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER audit_append_only BEFORE UPDATE OR DELETE ON audit_log
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

CREATE TABLE policy_rules (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  priority int NOT NULL,
  match jsonb NOT NULL,
  effect text NOT NULL CHECK (effect IN ('allow','require_approval','deny')),
  tier text NOT NULL CHECK (tier IN ('autonomous','conditional','restricted')),
  enabled boolean NOT NULL DEFAULT true
);

CREATE TABLE approvals (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  task_id uuid REFERENCES tasks(id),
  requested_by text NOT NULL,
  action jsonb NOT NULL,
  rationale text NOT NULL,
  status text NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending','approved','rejected','expired')),
  created_at timestamptz NOT NULL DEFAULT now(),
  decided_at timestamptz,
  decided_note text
);
CREATE INDEX approvals_status_idx ON approvals (status);

CREATE TABLE tools (
  id text PRIMARY KEY,
  kind text NOT NULL CHECK (kind IN ('builtin','mcp','forged')),
  current_version int NOT NULL DEFAULT 1
);
CREATE TABLE tool_versions (
  tool_id text NOT NULL REFERENCES tools(id),
  version int NOT NULL,
  manifest jsonb NOT NULL,
  code_hash text,
  trust_level int NOT NULL DEFAULT 0 CHECK (trust_level BETWEEN 0 AND 3),
  test_report jsonb,
  created_by text,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (tool_id, version)
);
CREATE TABLE tool_grants (
  agent_id text NOT NULL REFERENCES agents(id),
  tool_id text NOT NULL REFERENCES tools(id),
  PRIMARY KEY (agent_id, tool_id)
);

CREATE TABLE llm_calls (
  id bigserial PRIMARY KEY,
  ts timestamptz NOT NULL DEFAULT now(),
  task_id uuid,
  agent_id text,
  provider text,
  model text,
  tokens_in int,
  tokens_out int,
  cost_eur numeric(10,6) NOT NULL DEFAULT 0,
  latency_ms int
);
CREATE INDEX llm_calls_ts_idx ON llm_calls (ts DESC);

CREATE TABLE ledger_entries (
  id bigserial PRIMARY KEY,
  ts timestamptz NOT NULL DEFAULT now(),
  business_id uuid,
  goal_id uuid,
  agent_id text,
  kind text NOT NULL CHECK (kind IN ('cost_llm','cost_tool','revenue','fee','refund')),
  amount_eur numeric(12,4) NOT NULL,
  source text NOT NULL,
  verified boolean NOT NULL DEFAULT false
);
CREATE INDEX ledger_business_idx ON ledger_entries (business_id, ts);

CREATE TABLE budgets (
  scope text NOT NULL CHECK (scope IN ('global','business','agent','goal')),
  scope_id text NOT NULL,
  period text NOT NULL CHECK (period IN ('day','month','total')),
  cap_eur numeric(10,2) NOT NULL CHECK (cap_eur >= 0),
  PRIMARY KEY (scope, scope_id, period)
);

CREATE TABLE artifacts (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  task_id uuid REFERENCES tasks(id),
  kind text NOT NULL,
  title text,
  uri text,
  content_hash text,
  version int NOT NULL DEFAULT 1,
  created_by text,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE memories (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  scope text NOT NULL CHECK (scope IN ('global','business','agent')),
  scope_id text,
  content text NOT NULL,
  embedding vector(768),
  provenance jsonb NOT NULL DEFAULT '{}',
  confidence text NOT NULL CHECK (confidence IN ('verified','estimate','hypothesis')),
  created_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz
);
CREATE INDEX memories_scope_idx ON memories (scope, scope_id);
"""

DOWN = """
DROP TABLE IF EXISTS memories, artifacts, budgets, ledger_entries, llm_calls,
  tool_grants, tool_versions, tools, approvals, policy_rules, audit_log, events,
  task_dependencies, tasks, goals, agent_versions, agents CASCADE;
DROP FUNCTION IF EXISTS forbid_mutation();
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)
