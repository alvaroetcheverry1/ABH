"""Aislamiento entre propietarios impuesto por Postgres (RLS)."""

import psycopg
import pytest

from app import orchestrator as o
from app.db import enter_scope, leave_scope
from app.intel import pipeline as pl
from app.intel.scoring import Dim
from app.owners import FOUNDER_ID

A = "00000000-0000-0000-0000-0000000000a1"
B = "00000000-0000-0000-0000-0000000000b2"


@pytest.fixture()
def two(conn):
    conn.execute("INSERT INTO owners (id, name) VALUES (%s,'A'), (%s,'B')", (A, B))
    data = {}
    for who in (A, B):
        opp, _ = pl.add_opportunity(conn, f"Idea privada de {who[-2:]} zziso", owner_id=who)
        pl.apply_scores(conn, opp, {"demand": Dim(70, "estimate")})
        g = conn.execute("INSERT INTO goals (origin, statement, owner_id) VALUES ('user','g',%s) "
                         "RETURNING id", (who,)).fetchone()["id"]
        t, _ = o.create_task(conn, str(g), "x", {"w": who})
        conn.execute("INSERT INTO llm_calls (task_id, model, cost_eur) VALUES (%s,'m',1)", (t,))
        data[who] = {"opp": opp, "goal": str(g), "task": t}
    return data


def scoped(conn, who, role="member"):
    enter_scope(conn, who, role)


def test_member_only_sees_own_rows(conn, two):
    scoped(conn, A)
    try:
        titles = [r["title"] for r in conn.execute("SELECT title FROM opportunities").fetchall()]
        assert titles == ["Idea privada de a1 zziso"]
        tasks = {str(r["id"]) for r in conn.execute("SELECT id FROM tasks").fetchall()}
        assert tasks == {two[A]["task"]}
        assert conn.execute("SELECT count(*) AS n FROM llm_calls").fetchone()["n"] == 1
        # tablas hijas sin owner_id: filtradas por su padre
        scores = conn.execute("SELECT opportunity_id FROM opportunity_scores").fetchall()
        assert {str(r["opportunity_id"]) for r in scores} == {two[A]["opp"]}
        # eventos: el disparador les asigna el propietario de su tarea
        ev = conn.execute("SELECT DISTINCT owner_id FROM events").fetchall()
        assert {str(r["owner_id"]) for r in ev} <= {A}
    finally:
        leave_scope(conn)


def test_member_cannot_update_others_rows(conn, two):
    scoped(conn, A)
    try:
        n = conn.execute("UPDATE opportunities SET title='hackeada' WHERE id=%s",
                         (two[B]["opp"],)).rowcount
        assert n == 0
    finally:
        leave_scope(conn)
    assert conn.execute("SELECT title FROM opportunities WHERE id=%s", (two[B]["opp"],)
                        ).fetchone()["title"] != "hackeada"


def test_owner_cannot_be_spoofed_on_insert(conn, two):
    """Aunque un usuario pida escribir como otro, el propietario lo fija el origen o su sesión."""
    scoped(conn, A)
    try:
        conn.execute("INSERT INTO tasks (goal_id, type, idempotency_key) VALUES (%s,'x','zzspoof')",
                     (two[A]["goal"],))
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("INSERT INTO goals (origin, statement, owner_id) VALUES ('user','x',%s)", (B,))
    finally:
        conn.rollback()
        leave_scope(conn)


def test_task_inherits_owner_from_goal_even_if_other_owner_given(conn, two):
    t = conn.execute("INSERT INTO tasks (goal_id, type, idempotency_key, owner_id) "
                     "VALUES (%s,'x','zzinh',%s) RETURNING owner_id", (two[A]["goal"], B)).fetchone()
    assert str(t["owner_id"]) == A


def test_audit_is_write_only_for_members_and_readable_by_admin(conn, two):
    from app.audit import verify_chain, write_audit

    scoped(conn, A)
    try:
        write_audit(conn, actor="a", tool="t", action="x", decision="allowed")
        assert conn.execute("SELECT count(*) AS n FROM audit_log").fetchone()["n"] == 0
    finally:
        leave_scope(conn)
    scoped(conn, FOUNDER_ID, "admin")
    try:
        assert conn.execute("SELECT count(*) AS n FROM audit_log").fetchone()["n"] >= 1
    finally:
        leave_scope(conn)
    assert verify_chain(conn)  # la cadena sigue intacta aunque escriba un miembro


def test_admin_sees_everything(conn, two):
    scoped(conn, FOUNDER_ID, "admin")
    try:
        n = conn.execute("SELECT count(*) AS n FROM opportunities WHERE title LIKE '%zziso'"
                         ).fetchone()["n"]
        assert n == 2
    finally:
        leave_scope(conn)


def test_shared_market_data_is_readable_but_not_writable(conn, two):
    scoped(conn, A)
    try:
        conn.execute("SELECT count(*) FROM raw_items").fetchone()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE system_flags SET value='true' WHERE key='paused'")
    finally:
        conn.rollback()
        leave_scope(conn)


def test_agent_tools_only_see_task_owner_data(conn, two):
    """Un agente trabajando para A no puede leer oportunidades de B con sus herramientas."""
    from app.tools.registry import BUILTIN

    scoped(conn, A)
    try:
        titles = [r["title"] for r in BUILTIN["opportunity.list"].fn(conn, {}, {})]
        assert "Idea privada de a1 zziso" in titles and "Idea privada de b2 zziso" not in titles
    finally:
        leave_scope(conn)
