"""Interruptores de emergencia: global y por agente. Los aplica el código, no los prompts."""

import psycopg

from .events import emit


def is_paused(conn: psycopg.Connection) -> bool:
    row = conn.execute("SELECT value FROM system_flags WHERE key='paused'").fetchone()
    return bool(row and row["value"] is True)


def set_paused(conn: psycopg.Connection, paused: bool, actor: str = "user") -> None:
    conn.execute(
        "UPDATE system_flags SET value=%s::jsonb, updated_at=now() WHERE key='paused'",
        ("true" if paused else "false",),
    )
    emit(conn, "system.paused" if paused else "system.resumed", actor)


def agent_enabled(conn: psycopg.Connection, agent_id: str) -> bool:
    row = conn.execute("SELECT enabled FROM agents WHERE id=%s", (agent_id,)).fetchone()
    return bool(row and row["enabled"])


def set_agent_enabled(
    conn: psycopg.Connection, agent_id: str, enabled: bool, actor: str = "user"
) -> None:
    conn.execute("UPDATE agents SET enabled=%s WHERE id=%s", (enabled, agent_id))
    emit(conn, "agent.enabled" if enabled else "agent.disabled", actor, agent=agent_id)
