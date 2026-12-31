import json
from types import SimpleNamespace

import pytest

from app import orchestrator as o
from app.agents import manifest as mf
from app.agents.runtime import execute_next, parse_action
from app.tools.registry import ToolError, check_public_url


class ScriptedRouter:
    """Sustituye al router: devuelve respuestas predefinidas."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.seen = []

    def complete(self, conn, messages, tiers, **kw):
        self.seen.append(list(messages))
        return SimpleNamespace(text=self.replies.pop(0))


def j(**kw):
    return json.dumps(kw)


@pytest.fixture()
def manifests(conn):
    m = mf.load_manifests()
    mf.sync_to_db(conn, m)
    return m


def task_for(conn, agent):
    g = o.create_goal(conn, "user", "x")
    o.create_task(conn, g, "research", {"q": "x"}, agent_id=agent)
    return g


def test_manifests_load_and_sync(conn, manifests):
    assert {"ceo", "research.generic", "developer.basic"} <= set(manifests)
    n = conn.execute("SELECT count(*) AS n FROM tool_grants WHERE agent_id='research.generic'"
                     ).fetchone()["n"]
    assert n == 3


def test_agent_uses_tool_then_finishes(conn, manifests):
    task_for(conn, "research.generic")
    r = ScriptedRouter([
        j(action="tool", tool="memory.write", args={"content": "dato", "confidence": "estimate"}),
        j(action="final", output={"summary": "ok", "sources": []}),
    ])
    assert execute_next(conn, r, manifests["research.generic"]) == "done"
    assert conn.execute("SELECT count(*) AS n FROM memories").fetchone()["n"] >= 1


def test_missing_required_fields_are_requested_again(conn, manifests):
    task_for(conn, "research.generic")
    r = ScriptedRouter([
        j(action="final", output={"summary": "a"}),
        j(action="final", output={"summary": "a", "sources": ["u"]}),
    ])
    assert execute_next(conn, r, manifests["research.generic"]) == "done"
    assert "Faltan campos" in r.seen[1][-1]["content"]


def test_ungranted_tool_is_denied_even_if_model_asks(conn, manifests):
    """Simula inyección: el modelo intenta usar una herramienta que su agente no tiene."""
    task_for(conn, "developer.basic")
    r = ScriptedRouter([
        j(action="tool", tool="web.fetch", args={"url": "https://example.com"}),
        j(action="final", output={"summary": "no pude"}),
    ])
    assert execute_next(conn, r, manifests["developer.basic"]) == "done"
    assert "Denegado" in r.seen[1][-1]["content"]
    d = conn.execute("SELECT decision FROM audit_log WHERE actor='developer.basic' "
                     "ORDER BY id DESC LIMIT 1").fetchone()["decision"]
    assert d == "denied"


def test_repeated_call_loop_is_stopped(conn, manifests):
    task_for(conn, "research.generic")
    same = j(action="tool", tool="memory.write", args={"content": "x"})
    r = ScriptedRouter([same, same, same])
    assert execute_next(conn, r, manifests["research.generic"]) == "failed"


def test_step_limit(conn, manifests):
    task_for(conn, "research.generic")
    r = ScriptedRouter(["no json"] * 20)
    assert execute_next(conn, r, manifests["research.generic"]) == "failed"


def test_parse_action_tolerates_wrapping_text():
    assert parse_action('Claro:\n```json\n{"action":"final","output":{}}\n```')["action"] == "final"


@pytest.mark.parametrize("url", ["http://127.0.0.1/x", "http://localhost/", "file:///etc/passwd",
                                 "http://169.254.169.254/latest/meta-data", "ftp://a.com"])
def test_ssrf_protection(url):
    with pytest.raises(ToolError):
        check_public_url(url)


def test_developer_runs_code_in_sandbox(conn, manifests):
    from app import sandbox

    try:
        sandbox._docker()
    except sandbox.SandboxUnavailable:
        pytest.skip("sin docker")
    task_for(conn, "developer.basic")
    r = ScriptedRouter([
        j(action="tool", tool="sandbox.run", args={"code": "print(6*7)"}),
        j(action="final", output={"summary": "ok"}),
    ])
    assert execute_next(conn, r, manifests["developer.basic"]) == "done"
    assert '\\"stdout\\": \\"42' in r.seen[1][-1]["content"] or "42" in r.seen[1][-1]["content"]
