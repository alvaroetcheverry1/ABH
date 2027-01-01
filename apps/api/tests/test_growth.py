import json

import pytest

from app import growth
from app.businesses import create_business
from app.tools.registry import BUILTIN, ToolError


def ch(cid="gumroad", pr="alta", **kw):
    return {"id": cid, "priority": pr, "why": "Su público compra guías aquí",
            "first_action": "Publicar el PDF con precio de lanzamiento",
            "success_metric": "3 ventas en 30 días", **kw}


PLAN = {"summary": "Empezar por canales integrados y gratuitos para validar rápido.",
        "audience": "Freelancers", "positioning": "La guía más práctica",
        "channels": [ch("seo_articles", "media"), ch("gumroad"), ch("tiktok_nuevo", "baja")]}


def test_catalog_loads_and_has_integrated_channels():
    c = growth.catalog()
    assert c["gumroad"]["automation"] == "integrated" and c["reddit"]["automation"] == "closed"


def test_plan_is_sorted_and_marks_unverified_channels(conn):
    b = create_business(conn, name="Negocio growth zz", actor="user")
    out = growth.save_plan(conn, b, PLAN, "growth.strategist")
    assert out["unverified"] == ["tiktok_nuevo"] and "Gumroad" in out["priority_high"]
    saved = conn.execute("SELECT channels FROM businesses WHERE id=%s", (b,)).fetchone()["channels"]
    assert [c["id"] for c in saved] == ["gumroad", "seo_articles", "tiktok_nuevo"]
    assert saved[0]["automation"] == "integrated" and saved[2]["in_catalog"] is False
    d = conn.execute("SELECT decision FROM decisions WHERE business_id=%s ORDER BY id DESC LIMIT 1",
                     (b,)).fetchone()
    assert d["decision"] == "growth_plan"


@pytest.mark.parametrize("bad", [
    {**PLAN, "channels": []},
    {**PLAN, "channels": [ch(pr="urgente")]},
    {**PLAN, "channels": [{**ch(), "first_action": "algo"}]},
    {**PLAN, "summary": "corto"},
])
def test_invalid_plans_rejected(conn, bad):
    b = create_business(conn, name="Negocio growth malo zz", actor="user")
    with pytest.raises(ToolError):
        BUILTIN["growth.save_plan"].fn(conn, {"business_id": b, "plan": bad}, {"agent_id": "x"})


def test_tools_read_business_and_catalog(conn):
    b = create_business(conn, name="Negocio lectura zz", actor="user", description="desc")
    out = BUILTIN["business.get"].fn(conn, {"business_id": b}, {})
    assert out["business"]["name"] == "Negocio lectura zz"
    assert any(c["id"] == "gumroad" for c in BUILTIN["channels.catalog"].fn(conn, {}, {}))
    assert json.dumps(out, default=str)


def test_strategist_agent_is_registered_with_its_tools(conn):
    n = conn.execute("SELECT count(*) AS n FROM tool_grants WHERE agent_id='growth.strategist'"
                     ).fetchone()["n"]
    assert n == 4
