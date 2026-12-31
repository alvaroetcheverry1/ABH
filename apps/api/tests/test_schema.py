import psycopg
import pytest

from app.config import settings


@pytest.fixture()
def conn():
    try:
        c = psycopg.connect(settings.database_url, autocommit=False)
    except psycopg.OperationalError:
        pytest.skip("Postgres no disponible")
    yield c
    c.rollback()
    c.close()


def _goal(cur) -> str:
    cur.execute("INSERT INTO goals (origin, statement) VALUES ('user','t') RETURNING id")
    return cur.fetchone()[0]


def test_task_idempotency_key_is_unique(conn):
    cur = conn.cursor()
    gid = _goal(cur)
    cur.execute("INSERT INTO tasks (goal_id, type, idempotency_key) VALUES (%s,'x','k1')", (gid,))
    with pytest.raises(psycopg.errors.UniqueViolation):
        cur.execute(
            "INSERT INTO tasks (goal_id, type, idempotency_key) VALUES (%s,'x','k1')", (gid,)
        )


@pytest.mark.parametrize("table", ["events", "audit_log"])
def test_logs_are_append_only(conn, table):
    cur = conn.cursor()
    if table == "events":
        cur.execute("INSERT INTO events (kind, actor) VALUES ('k','a')")
        stmt = "UPDATE events SET actor='b'"
    else:
        cur.execute(
            "INSERT INTO audit_log (actor, tool, action, decision) "
            "VALUES ('a','t','x','allowed')"
        )
        stmt = "DELETE FROM audit_log"
    with pytest.raises(psycopg.errors.RaiseException):
        cur.execute(stmt)
