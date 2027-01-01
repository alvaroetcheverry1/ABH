"""Aislamiento en la base de datos (Row-Level Security) y sesiones de usuario

Revision ID: 0015
Revises: 0014

- Rol abe_app sin privilegios de propietario: todo lo que hace un usuario (API) o un agente
  trabajando para un usuario se ejecuta con SET ROLE abe_app, así que RLS siempre aplica.
- El propietario de cada fila lo fija un disparador a partir de su origen (tarea, objetivo,
  negocio, oportunidad...), o del usuario de la sesión. El código no tiene que acordarse.
- Procesos del sistema (worker, ingesta, webhooks) usan el rol propietario y ven todo.
"""

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

FOUNDER = "00000000-0000-0000-0000-000000000001"
OWNED = ["goals", "tasks", "opportunities", "experiments", "products", "ledger_entries",
         "llm_calls", "approvals", "memories", "artifacts", "payment_events", "businesses",
         "decisions"]
CHILDREN = {  # tablas sin owner_id: visibles si su padre es visible
    "opportunity_scores": "opportunities o WHERE o.id = opportunity_id",
    "opportunity_reviews": "opportunities o WHERE o.id = opportunity_id",
    "experiment_metrics": "experiments e WHERE e.id = experiment_id",
    "task_dependencies": "tasks t WHERE t.id = task_id",
}
SHARED_READ = ["sources", "raw_items", "signals", "agents", "agent_versions", "tools",
               "tool_versions", "tool_grants", "policy_rules", "budgets", "system_flags",
               "owners"]

CUR = "nullif(current_setting('app.owner_id', true), '')::uuid"
ADMIN = "coalesce(current_setting('app.role', true), '') = 'admin'"

UP = f"""
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'abe_app') THEN
    CREATE ROLE abe_app NOLOGIN NOINHERIT;
  END IF;
END $$;
GRANT abe_app TO CURRENT_USER;
GRANT USAGE ON SCHEMA public TO abe_app;

ALTER TABLE owners ADD COLUMN password_hash text;
CREATE TABLE sessions (
  id bigserial PRIMARY KEY,
  token_hash text NOT NULL UNIQUE,
  owner_id uuid NOT NULL REFERENCES owners(id),
  created_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL,
  revoked_at timestamptz
);
CREATE TABLE login_attempts (
  id bigserial PRIMARY KEY,
  email text NOT NULL,
  ok boolean NOT NULL,
  ts timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX login_attempts_idx ON login_attempts (email, ts DESC);

ALTER TABLE events ADD COLUMN owner_id uuid REFERENCES owners(id);
CREATE INDEX events_owner_idx ON events (owner_id, id DESC);

-- Último hash de auditoría sin exponer la tabla (la cadena debe seguir aunque RLS la oculte)
CREATE FUNCTION audit_last_hash() RETURNS text LANGUAGE sql SECURITY DEFINER
  SET search_path = public AS $$ SELECT hash FROM audit_log ORDER BY id DESC LIMIT 1 $$;
GRANT EXECUTE ON FUNCTION audit_last_hash() TO abe_app;

CREATE FUNCTION set_owner() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
  SET search_path = public AS $$
DECLARE parent uuid;
BEGIN
  IF TG_TABLE_NAME = 'tasks' THEN
    SELECT owner_id INTO parent FROM goals WHERE id = NEW.goal_id;
  ELSIF TG_TABLE_NAME IN ('goals', 'decisions') AND NEW.business_id IS NOT NULL THEN
    SELECT owner_id INTO parent FROM businesses WHERE id = NEW.business_id;
  ELSIF TG_TABLE_NAME IN ('llm_calls', 'approvals', 'artifacts') AND NEW.task_id IS NOT NULL THEN
    SELECT owner_id INTO parent FROM tasks WHERE id = NEW.task_id;
  ELSIF TG_TABLE_NAME = 'ledger_entries' THEN
    IF NEW.business_id IS NOT NULL THEN
      SELECT owner_id INTO parent FROM businesses WHERE id = NEW.business_id;
    ELSIF NEW.goal_id IS NOT NULL THEN
      SELECT owner_id INTO parent FROM goals WHERE id = NEW.goal_id;
    END IF;
  ELSIF TG_TABLE_NAME IN ('experiments', 'businesses') AND NEW.opportunity_id IS NOT NULL THEN
    SELECT owner_id INTO parent FROM opportunities WHERE id = NEW.opportunity_id;
  ELSIF TG_TABLE_NAME = 'products' THEN
    IF NEW.business_id IS NOT NULL THEN
      SELECT owner_id INTO parent FROM businesses WHERE id = NEW.business_id;
    ELSIF NEW.opportunity_id IS NOT NULL THEN
      SELECT owner_id INTO parent FROM opportunities WHERE id = NEW.opportunity_id;
    END IF;
  ELSIF TG_TABLE_NAME = 'payment_events' AND NEW.experiment_id IS NOT NULL THEN
    SELECT owner_id INTO parent FROM experiments WHERE id = NEW.experiment_id;
  END IF;
  -- El origen manda; si no hay origen: el indicado, el de la sesión o el fundador.
  NEW.owner_id := coalesce(parent, NEW.owner_id, {CUR}, '{FOUNDER}'::uuid);
  RETURN NEW;
END $$;

CREATE FUNCTION set_event_owner() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
  SET search_path = public AS $$
BEGIN
  IF NEW.owner_id IS NULL AND NEW.task_id IS NOT NULL THEN
    SELECT owner_id INTO NEW.owner_id FROM tasks WHERE id = NEW.task_id;
  END IF;
  IF NEW.owner_id IS NULL AND NEW.goal_id IS NOT NULL THEN
    SELECT owner_id INTO NEW.owner_id FROM goals WHERE id = NEW.goal_id;
  END IF;
  IF NEW.owner_id IS NULL AND NEW.business_id IS NOT NULL THEN
    SELECT owner_id INTO NEW.owner_id FROM businesses WHERE id = NEW.business_id;
  END IF;
  NEW.owner_id := coalesce(NEW.owner_id, {CUR});  -- NULL = evento del sistema
  RETURN NEW;
END $$;
CREATE TRIGGER events_owner BEFORE INSERT ON events FOR EACH ROW EXECUTE FUNCTION set_event_owner();
"""
for t in OWNED:
    UP += (f"ALTER TABLE {t} ALTER COLUMN owner_id DROP DEFAULT;\n"
           f"CREATE TRIGGER {t}_owner BEFORE INSERT ON {t} FOR EACH ROW EXECUTE FUNCTION set_owner();\n"
           f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY;\n"
           f"CREATE POLICY {t}_isolation ON {t} TO abe_app USING (owner_id = {CUR} OR {ADMIN}) "
           f"WITH CHECK (owner_id = {CUR} OR {ADMIN});\n"
           f"GRANT SELECT, INSERT, UPDATE ON {t} TO abe_app;\n")
for t, parent in CHILDREN.items():
    UP += (f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY;\n"
           f"CREATE POLICY {t}_isolation ON {t} TO abe_app USING (EXISTS (SELECT 1 FROM {parent})) "
           f"WITH CHECK (EXISTS (SELECT 1 FROM {parent}));\n"
           f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO abe_app;\n")
UP += f"""
ALTER TABLE events ENABLE ROW LEVEL SECURITY;
CREATE POLICY events_read ON events FOR SELECT TO abe_app USING (owner_id = {CUR} OR {ADMIN});
CREATE POLICY events_write ON events FOR INSERT TO abe_app WITH CHECK (owner_id = {CUR} OR {ADMIN});
GRANT SELECT, INSERT ON events TO abe_app;

ALTER TABLE audit_log ENABLE ROW LEVEL SECURITY;
CREATE POLICY audit_read ON audit_log FOR SELECT TO abe_app USING ({ADMIN});
CREATE POLICY audit_write ON audit_log FOR INSERT TO abe_app WITH CHECK (true);
GRANT SELECT, INSERT ON audit_log TO abe_app;

ALTER TABLE learnings ENABLE ROW LEVEL SECURITY;
CREATE POLICY learnings_read ON learnings FOR SELECT TO abe_app
  USING (owner_id IS NULL OR owner_id = {CUR} OR {ADMIN});
CREATE POLICY learnings_write ON learnings FOR INSERT TO abe_app WITH CHECK (owner_id = {CUR});
GRANT SELECT, INSERT ON learnings TO abe_app;

GRANT SELECT ON {", ".join(SHARED_READ)} TO abe_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO abe_app;
REVOKE ALL ON sessions, login_attempts FROM abe_app;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    down = "DROP TRIGGER IF EXISTS events_owner ON events; DROP FUNCTION IF EXISTS set_event_owner();"
    for t in OWNED:
        down += (f"DROP POLICY IF EXISTS {t}_isolation ON {t}; ALTER TABLE {t} DISABLE ROW LEVEL "
                 f"SECURITY; DROP TRIGGER IF EXISTS {t}_owner ON {t}; ALTER TABLE {t} ALTER COLUMN "
                 f"owner_id SET DEFAULT '{FOUNDER}';")
    for t in CHILDREN:
        down += f"DROP POLICY IF EXISTS {t}_isolation ON {t}; ALTER TABLE {t} DISABLE ROW LEVEL SECURITY;"
    down += ("DROP POLICY IF EXISTS events_read ON events; DROP POLICY IF EXISTS events_write ON events;"
             "ALTER TABLE events DISABLE ROW LEVEL SECURITY; ALTER TABLE events DROP COLUMN owner_id;"
             "DROP POLICY IF EXISTS audit_read ON audit_log; DROP POLICY IF EXISTS audit_write ON audit_log;"
             "ALTER TABLE audit_log DISABLE ROW LEVEL SECURITY;"
             "DROP POLICY IF EXISTS learnings_read ON learnings;"
             "DROP POLICY IF EXISTS learnings_write ON learnings;"
             "ALTER TABLE learnings DISABLE ROW LEVEL SECURITY;"
             "DROP FUNCTION IF EXISTS set_owner(); DROP FUNCTION IF EXISTS audit_last_hash();"
             "DROP TABLE IF EXISTS login_attempts, sessions; ALTER TABLE owners DROP COLUMN password_hash;"
             "REVOKE ALL ON ALL TABLES IN SCHEMA public FROM abe_app;"
             "REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM abe_app;"
             "REVOKE USAGE ON SCHEMA public FROM abe_app;")
    op.execute(down)
