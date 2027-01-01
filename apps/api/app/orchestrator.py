"""Orquestador: objetivos, tareas con dependencias, leases, reintentos e idempotencia.

Todas las funciones reciben una conexión; el llamador decide cuándo confirmar.
"""

import hashlib
import json
from collections.abc import Sequence
from typing import Any

import psycopg

from .control import agent_enabled, is_paused
from .events import emit


def create_goal(
    conn: psycopg.Connection,
    origin: str,
    statement: str,
    *,
    success_criteria: dict[str, Any] | None = None,
    budget_eur: float = 0,
    business_id: str | None = None,
) -> str:
    row = conn.execute(
        "INSERT INTO goals (origin, statement, success_criteria, budget_eur, business_id) "
        "VALUES (%s,%s,%s,%s,%s) RETURNING id",
        (origin, statement, json.dumps(success_criteria or {}), budget_eur, business_id),
    ).fetchone()
    gid = str(row["id"])
    emit(conn, "goal.created", origin, goal_id=gid, statement=statement)
    return gid


def idempotency_key(goal_id: str, type_: str, payload: dict[str, Any]) -> str:
    canon = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(f"{goal_id}|{type_}|{canon}".encode()).hexdigest()


def create_task(
    conn: psycopg.Connection,
    goal_id: str,
    type_: str,
    input_: dict[str, Any] | None = None,
    *,
    agent_id: str | None = None,
    depends_on: Sequence[str] = (),
    budget_eur: float = 0,
    parent_task_id: str | None = None,
    key: str | None = None,
    max_attempts: int = 3,
) -> tuple[str, bool]:
    """Crea una tarea. Devuelve (id, creada). Si la clave ya existe, devuelve la existente."""
    payload = input_ or {}
    key = key or idempotency_key(goal_id, type_, payload)
    status = "pending" if depends_on else "ready"
    row = conn.execute(
        "INSERT INTO tasks (goal_id, parent_task_id, type, agent_id, input, status,"
        " idempotency_key, budget_eur, max_attempts) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) "
        "ON CONFLICT (idempotency_key) DO NOTHING RETURNING id",
        (goal_id, parent_task_id, type_, agent_id, json.dumps(payload), status, key,
         budget_eur, max_attempts),
    ).fetchone()
    if row is None:
        existing = conn.execute(
            "SELECT id FROM tasks WHERE idempotency_key=%s", (key,)
        ).fetchone()
        return str(existing["id"]), False
    tid = str(row["id"])
    for dep in depends_on:
        conn.execute(
            "INSERT INTO task_dependencies (task_id, depends_on) VALUES (%s,%s)", (tid, dep)
        )
    emit(conn, "task.created", "orchestrator", goal_id=goal_id, task_id=tid, type=type_)
    return tid, True


def promote_ready(conn: psycopg.Connection) -> int:
    """Pasa a 'ready' las tareas pendientes cuyas dependencias están todas 'done'."""
    cur = conn.execute(
        """
        UPDATE tasks t SET status='ready', updated_at=now()
        WHERE t.status='pending' AND NOT EXISTS (
          SELECT 1 FROM task_dependencies d JOIN tasks p ON p.id=d.depends_on
          WHERE d.task_id=t.id AND p.status <> 'done')
        """
    )
    return cur.rowcount


def claim_task(
    conn: psycopg.Connection, agent_id: str, *, lease_seconds: int = 300
) -> dict[str, Any] | None:
    """Reserva la siguiente tarea lista para el agente. Respeta los interruptores."""
    if is_paused(conn) or not agent_enabled(conn, agent_id):
        return None
    row = conn.execute(
        """
        SELECT id FROM tasks
        WHERE status='ready' AND (agent_id=%s OR agent_id IS NULL)
          AND (not_before IS NULL OR not_before <= now())
        ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED
        """,
        (agent_id,),
    ).fetchone()
    if row is None:
        return None
    task = conn.execute(
        "UPDATE tasks SET status='running', agent_id=%s,"
        " attempts = attempts + CASE WHEN output ? 'checkpoint' THEN 0 ELSE 1 END,"
        " lease_until=now() + make_interval(secs => %s), updated_at=now() "
        "WHERE id=%s RETURNING *",
        (agent_id, lease_seconds, row["id"]),
    ).fetchone()
    emit(conn, "task.started", agent_id, goal_id=str(task["goal_id"]), task_id=str(task["id"]))
    return task


def _refresh_goal(conn: psycopg.Connection, goal_id: str) -> None:
    row = conn.execute(
        "SELECT count(*) FILTER (WHERE status NOT IN ('done','failed','cancelled')) AS open,"
        " count(*) FILTER (WHERE status='failed') AS failed, count(*) AS total "
        "FROM tasks WHERE goal_id=%s",
        (goal_id,),
    ).fetchone()
    if row["total"] and row["open"] == 0:
        status = "failed" if row["failed"] else "done"
        conn.execute(
            "UPDATE goals SET status=%s WHERE id=%s AND status='active'", (status, goal_id)
        )
        emit(conn, f"goal.{status}", "orchestrator", goal_id=goal_id)


def complete_task(conn: psycopg.Connection, task_id: str, output: dict[str, Any]) -> None:
    row = conn.execute(
        "UPDATE tasks SET status='done', output=%s, lease_until=NULL, updated_at=now() "
        "WHERE id=%s AND status='running' RETURNING goal_id, agent_id",
        (json.dumps(output, default=str), task_id),
    ).fetchone()
    if row is None:
        raise ValueError("La tarea no está en ejecución")
    gid = str(row["goal_id"])
    emit(conn, "task.done", row["agent_id"] or "system", goal_id=gid, task_id=task_id)
    promote_ready(conn)
    _refresh_goal(conn, gid)


def _cancel_dependents(conn: psycopg.Connection, task_id: str) -> None:
    conn.execute(
        """
        WITH RECURSIVE dep AS (
          SELECT task_id FROM task_dependencies WHERE depends_on=%s
          UNION
          SELECT d.task_id FROM task_dependencies d JOIN dep ON d.depends_on=dep.task_id)
        UPDATE tasks SET status='cancelled', updated_at=now()
        WHERE id IN (SELECT task_id FROM dep) AND status IN ('pending','ready')
        """,
        (task_id,),
    )


def fail_task(conn: psycopg.Connection, task_id: str, error: str) -> str:
    """Reintenta si quedan intentos; si no, falla y cancela las tareas dependientes."""
    t = conn.execute(
        "SELECT goal_id, agent_id, attempts, max_attempts FROM tasks "
        "WHERE id=%s AND status='running' FOR UPDATE",
        (task_id,),
    ).fetchone()
    if t is None:
        raise ValueError("La tarea no está en ejecución")
    gid = str(t["goal_id"])
    if t["attempts"] < t["max_attempts"]:
        conn.execute(
            "UPDATE tasks SET status='ready', lease_until=NULL, updated_at=now() WHERE id=%s",
            (task_id,),
        )
        emit(conn, "task.retry", t["agent_id"] or "system", goal_id=gid, task_id=task_id,
             error=error)
        return "ready"
    conn.execute(
        "UPDATE tasks SET status='failed', output=%s, lease_until=NULL, updated_at=now() "
        "WHERE id=%s",
        (json.dumps({"error": error}), task_id),
    )
    _cancel_dependents(conn, task_id)
    emit(conn, "task.failed", t["agent_id"] or "system", goal_id=gid, task_id=task_id,
         error=error)
    _refresh_goal(conn, gid)
    return "failed"


def reap_expired(conn: psycopg.Connection) -> int:
    """Recupera tareas cuyo agente dejó de responder (lease caducado)."""
    rows = conn.execute(
        "SELECT id FROM tasks WHERE status='running' AND lease_until < now() FOR UPDATE"
    ).fetchall()
    for r in rows:
        fail_task(conn, str(r["id"]), "lease caducado")
    return len(rows)
