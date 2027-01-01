import pytest

from app import deploy, landing, policy
from app import orchestrator as o
from app.intel import pipeline as pl
from app.intel import validation as v
from app.tools.registry import BUILTIN


def make_exp(conn, tmp_path, monkeypatch, title="Guia de prueba publicacion"):
    monkeypatch.setattr(landing, "SITES_DIR", tmp_path)
    monkeypatch.setattr("app.deploy.SITES_DIR", tmp_path, raising=False)
    path = landing.build(landing.LandingSpec(
        title=title, headline="Titular de prueba", subheadline="s",
        benefits=["primer beneficio real", "segundo beneficio real"], price_eur=9))
    opp, _ = pl.add_opportunity(conn, f"{title} opp")
    exp = v.create_experiment(conn, opp, "h")
    conn.execute("UPDATE experiments SET landing_path=%s WHERE id=%s", (str(path), exp))
    return exp


def test_publish_stages_root_and_landing_and_records(conn, tmp_path, monkeypatch):
    exp = make_exp(conn, tmp_path, monkeypatch)
    staged = {}

    def fake_publish(folder, project):
        staged["files"] = sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file())
        staged["project"] = project
        return "https://x.pages.dev"

    monkeypatch.setattr(deploy, "publish", fake_publish)
    monkeypatch.setattr(landing, "SITES_DIR", tmp_path)
    import app.landing as ld
    monkeypatch.setattr(ld, "SITES_DIR", tmp_path)
    url = deploy.publish_experiment(conn, exp, "user")
    assert "index.html" in staged["files"] and any(f.endswith("/index.html") for f in staged["files"])
    assert url.endswith("/guia-de-prueba-publicacion/")
    row = conn.execute("SELECT published_url FROM experiments WHERE id=%s", (exp,)).fetchone()
    assert row["published_url"] == url
    a = conn.execute("SELECT tool FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
    assert a["tool"] == "landing.publish"


def test_rejects_paths_outside_sites(conn, tmp_path, monkeypatch):
    exp = make_exp(conn, tmp_path, monkeypatch)
    conn.execute("UPDATE experiments SET landing_path='/etc/passwd' WHERE id=%s", (exp,))
    with pytest.raises(deploy.DeployError):
        deploy.publish_experiment(conn, exp, "user")


def test_approval_is_single_use_for_agent_publish(conn):
    conn.execute("INSERT INTO agents (id, department) VALUES ('pub.agent','t')")
    conn.execute("INSERT INTO tool_grants (agent_id, tool_id) SELECT 'pub.agent', 'landing.publish' "
                 "WHERE EXISTS (SELECT 1 FROM tools WHERE id='landing.publish')")
    conn.execute("INSERT INTO tools (id, kind) VALUES ('landing.publish','builtin') ON CONFLICT DO NOTHING")
    conn.execute("INSERT INTO tool_grants (agent_id, tool_id) VALUES ('pub.agent','landing.publish') "
                 "ON CONFLICT DO NOTHING")
    g = o.create_goal(conn, "user", "x")
    tid, _ = o.create_task(conn, g, "pub", {}, agent_id="pub.agent")
    o.claim_task(conn, "pub.agent")
    kw = {"agent_id": "pub.agent", "tool_id": "landing.publish", "action": "call",
          "effect": BUILTIN["landing.publish"].effect, "params": {"experiment_id": "e1"},
          "task_id": tid}
    d1 = policy.guard(conn, **kw)
    assert d1.decision == "needs_approval"
    policy.decide_approval(conn, d1.approval_id, True)
    o.claim_task(conn, "pub.agent")  # la tarea se reanuda
    d2 = policy.guard(conn, **kw)
    assert d2.decision == "allowed" and d2.reason == "aprobación humana previa"
    d3 = policy.guard(conn, **kw)  # la aprobación ya se gastó
    assert d3.decision == "needs_approval"
    other = policy.guard(conn, **{**kw, "params": {"experiment_id": "otro"}})
    assert other.decision == "needs_approval"  # otros parámetros: nueva aprobación
