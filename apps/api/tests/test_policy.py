import pytest

from app import audit, control, policy
from app import orchestrator as o


def setup(conn, grant=True):
    conn.execute("INSERT INTO agents (id, department) VALUES ('p.agent','test')")
    conn.execute("INSERT INTO tools (id, kind) VALUES ('t.tool','builtin')")
    if grant:
        conn.execute("INSERT INTO tool_grants (agent_id, tool_id) VALUES ('p.agent','t.tool')")


def g(conn, effect, **kw):
    return policy.guard(conn, agent_id="p.agent", tool_id="t.tool", action="do",
                        effect=effect, **kw)


def test_read_is_autonomous(conn):
    setup(conn)
    assert g(conn, "lectura").decision == "allowed"


def test_external_write_needs_approval_and_blocks_task(conn):
    setup(conn)
    goal = o.create_goal(conn, "user", "x")
    tid, _ = o.create_task(conn, goal, "pub", {}, agent_id="p.agent")
    o.claim_task(conn, "p.agent")
    d = g(conn, "escritura_externa", task_id=tid, params={"api_key": "SECRET123"})
    assert d.decision == "needs_approval" and d.tier == "conditional" and d.approval_id
    st = conn.execute("SELECT status FROM tasks WHERE id=%s", (tid,)).fetchone()["status"]
    assert st == "awaiting_approval"
    policy.decide_approval(conn, d.approval_id, True, "ok")
    st = conn.execute("SELECT status FROM tasks WHERE id=%s", (tid,)).fetchone()["status"]
    assert st == "ready"
    with pytest.raises(ValueError):
        policy.decide_approval(conn, d.approval_id, True)


def test_rejection_cancels_task(conn):
    setup(conn)
    goal = o.create_goal(conn, "user", "x")
    tid, _ = o.create_task(conn, goal, "pub", {}, agent_id="p.agent")
    o.claim_task(conn, "p.agent")
    d = g(conn, "financiero", task_id=tid)
    assert d.tier == "restricted"
    policy.decide_approval(conn, d.approval_id, False)
    st = conn.execute("SELECT status FROM tasks WHERE id=%s", (tid,)).fetchone()["status"]
    assert st == "cancelled"


def test_no_grant_is_denied(conn):
    setup(conn, grant=False)
    assert g(conn, "lectura").decision == "denied"


def test_unknown_effect_denied(conn):
    setup(conn)
    assert g(conn, "inventado").decision == "denied"


def test_explicit_rule_overrides_default(conn):
    setup(conn)
    conn.execute(
        "INSERT INTO policy_rules (priority, match, effect, tier) "
        "VALUES (1, '{\"tool_id\":\"t.tool\",\"effect\":\"lectura\"}', 'deny', 'restricted')"
    )
    assert g(conn, "lectura").decision == "denied"


def test_pause_denies_everything(conn):
    setup(conn)
    control.set_paused(conn, True)
    assert g(conn, "lectura").decision == "denied"


def test_audit_chain_and_redaction(conn):
    setup(conn)
    g(conn, "lectura", params={"password": "hunter2", "q": "x"})
    g(conn, "lectura")
    row = conn.execute(
        "SELECT input_redacted FROM audit_log WHERE actor='p.agent' ORDER BY id LIMIT 1"
    ).fetchone()
    assert row["input_redacted"]["password"] == "[REDACTED]"
    assert audit.verify_chain(conn)
