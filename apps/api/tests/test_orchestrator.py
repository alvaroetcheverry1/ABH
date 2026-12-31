from app import control
from app import orchestrator as o


def agent(conn, aid="a1"):
    conn.execute("INSERT INTO agents (id, department) VALUES (%s,'test') ON CONFLICT DO NOTHING",
                 (aid,))
    return aid


def test_duplicate_task_is_not_created_twice(conn):
    g = o.create_goal(conn, "user", "x")
    t1, new1 = o.create_task(conn, g, "research", {"q": "a"})
    t2, new2 = o.create_task(conn, g, "research", {"q": "a"})
    assert new1 and not new2 and t1 == t2


def test_dependencies_gate_execution(conn):
    a = agent(conn)
    g = o.create_goal(conn, "user", "x")
    t1, _ = o.create_task(conn, g, "one", {})
    t2, _ = o.create_task(conn, g, "two", {}, depends_on=[t1])
    first = o.claim_task(conn, a)
    assert str(first["id"]) == t1
    assert o.claim_task(conn, a) is None  # t2 sigue bloqueada
    o.complete_task(conn, t1, {"ok": True})
    second = o.claim_task(conn, a)
    assert str(second["id"]) == t2
    o.complete_task(conn, t2, {})
    assert conn.execute("SELECT status FROM goals WHERE id=%s", (g,)).fetchone()["status"] == "done"


def test_retry_then_fail_cancels_dependents(conn):
    a = agent(conn)
    g = o.create_goal(conn, "user", "x")
    t1, _ = o.create_task(conn, g, "one", {}, max_attempts=2)
    t2, _ = o.create_task(conn, g, "two", {}, depends_on=[t1])
    o.claim_task(conn, a)
    assert o.fail_task(conn, t1, "boom") == "ready"
    o.claim_task(conn, a)
    assert o.fail_task(conn, t1, "boom") == "failed"
    st = conn.execute("SELECT status FROM tasks WHERE id=%s", (t2,)).fetchone()["status"]
    assert st == "cancelled"
    assert conn.execute("SELECT status FROM goals WHERE id=%s", (g,)).fetchone()["status"] == "failed"


def test_expired_lease_is_recovered(conn):
    a = agent(conn)
    g = o.create_goal(conn, "user", "x")
    t, _ = o.create_task(conn, g, "one", {})
    o.claim_task(conn, a)
    conn.execute("UPDATE tasks SET lease_until = now() - interval '1 minute' WHERE id=%s", (t,))
    assert o.reap_expired(conn) == 1
    again = o.claim_task(conn, a)
    assert str(again["id"]) == t and again["attempts"] == 2


def test_kill_switches_stop_claims(conn):
    a = agent(conn)
    g = o.create_goal(conn, "user", "x")
    o.create_task(conn, g, "one", {})
    control.set_agent_enabled(conn, a, False)
    assert o.claim_task(conn, a) is None
    control.set_agent_enabled(conn, a, True)
    control.set_paused(conn, True)
    assert o.claim_task(conn, a) is None
    control.set_paused(conn, False)
    assert o.claim_task(conn, a) is not None
