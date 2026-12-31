import json
from typing import Any

import psycopg


def emit(
    conn: psycopg.Connection,
    kind: str,
    actor: str,
    *,
    business_id: str | None = None,
    goal_id: str | None = None,
    task_id: str | None = None,
    **payload: Any,
) -> None:
    conn.execute(
        "INSERT INTO events (kind, actor, business_id, goal_id, task_id, payload) "
        "VALUES (%s,%s,%s,%s,%s,%s)",
        (kind, actor, business_id, goal_id, task_id, json.dumps(payload, default=str)),
    )
