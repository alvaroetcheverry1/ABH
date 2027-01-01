"""Disparador de propietario genérico (lee los campos vía JSON: válido en cualquier tabla)

Revision ID: 0016
Revises: 0015
"""

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

FOUNDER = "00000000-0000-0000-0000-000000000001"
CUR = "nullif(current_setting('app.owner_id', true), '')::uuid"

BODY = f"""
CREATE OR REPLACE FUNCTION set_owner() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
  SET search_path = public AS $$
DECLARE
  j jsonb := to_jsonb(NEW);
  parent uuid;
BEGIN
  -- El origen manda (no se puede escribir en nombre de otro propietario).
  IF TG_TABLE_NAME = 'tasks' THEN
    SELECT owner_id INTO parent FROM goals WHERE id = (j->>'goal_id')::uuid;
  END IF;
  IF parent IS NULL AND j->>'task_id' IS NOT NULL AND TG_TABLE_NAME <> 'tasks' THEN
    SELECT owner_id INTO parent FROM tasks WHERE id = (j->>'task_id')::uuid;
  END IF;
  IF parent IS NULL AND j->>'business_id' IS NOT NULL AND TG_TABLE_NAME <> 'businesses' THEN
    SELECT owner_id INTO parent FROM businesses WHERE id = (j->>'business_id')::uuid;
  END IF;
  IF parent IS NULL AND j->>'goal_id' IS NOT NULL AND TG_TABLE_NAME <> 'goals' THEN
    SELECT owner_id INTO parent FROM goals WHERE id = (j->>'goal_id')::uuid;
  END IF;
  IF parent IS NULL AND j->>'opportunity_id' IS NOT NULL THEN
    SELECT owner_id INTO parent FROM opportunities WHERE id = (j->>'opportunity_id')::uuid;
  END IF;
  IF parent IS NULL AND j->>'experiment_id' IS NOT NULL THEN
    SELECT owner_id INTO parent FROM experiments WHERE id = (j->>'experiment_id')::uuid;
  END IF;
  NEW.owner_id := coalesce(parent, NEW.owner_id, {CUR}, '{FOUNDER}'::uuid);
  RETURN NEW;
END $$;
"""


def upgrade() -> None:
    op.execute(BODY)


def downgrade() -> None:
    pass  # la versión de 0015 queda sustituida; volver a 0014 elimina la función
