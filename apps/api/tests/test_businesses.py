import pytest

from app import businesses as bz
from app.intel import pipeline as pl

OTHER = "00000000-0000-0000-0000-0000000000aa"


def mk(conn, **kw):
    return bz.create_business(conn, name=kw.pop("name", "Negocio zzbiz"), actor="ceo", **kw)


def test_create_is_idempotent_per_opportunity_and_moves_products(conn):
    opp, _ = pl.add_opportunity(conn, "Oportunidad negocio zzbiz")
    conn.execute("INSERT INTO products (opportunity_id, title, kind, price_eur) "
                 "VALUES (%s,'Prod zzbiz','guide',9)", (opp,))
    b1 = mk(conn, opportunity_id=opp)
    assert mk(conn, opportunity_id=opp) == b1
    assert conn.execute("SELECT business_id FROM products WHERE title='Prod zzbiz'"
                        ).fetchone()["business_id"] is not None
    d = conn.execute("SELECT decision FROM decisions WHERE business_id=%s", (b1,)).fetchone()
    assert d["decision"] == "create_business"


def test_lifecycle_rules(conn):
    b = mk(conn, status="ready_to_launch")
    with pytest.raises(ValueError, match="persona"):
        bz.transition(conn, b, "operating", actor="ceo", reason="listo")
    bz.transition(conn, b, "operating", actor="user", reason="lanzamos")
    with pytest.raises(ValueError):
        bz.transition(conn, b, "research", actor="user", reason="x" * 5)
    bz.transition(conn, b, "closed", actor="ceo", reason="sin ventas en 60 días")
    with pytest.raises(ValueError):
        bz.transition(conn, b, "operating", actor="user", reason="reabrir")
    with pytest.raises(ValueError):
        bz.record_decision(conn, actor="ceo", decision="x", rationale="")


def test_pnl_counts_only_verified_revenue_and_ai_costs(conn):
    b = mk(conn)
    for kind, amt, ver in [("revenue", 100, True), ("revenue", 500, False), ("fee", -4, True),
                           ("refund", -10, True)]:
        conn.execute("INSERT INTO ledger_entries (business_id, kind, amount_eur, source, verified) "
                     "VALUES (%s,%s,%s,'t',%s)", (b, kind, amt, ver))
    g = conn.execute("INSERT INTO goals (origin, statement, business_id) VALUES ('ceo','g',%s) "
                     "RETURNING id", (b,)).fetchone()["id"]
    t = conn.execute("INSERT INTO tasks (goal_id, type, idempotency_key) VALUES (%s,'x','zzbizk') "
                     "RETURNING id", (g,)).fetchone()["id"]
    conn.execute("INSERT INTO llm_calls (task_id, model, cost_eur) VALUES (%s,'m',2.5)", (t,))
    p = bz.pnl(conn, b)
    assert p["revenue_eur"] == 100 and p["costs_eur"] == 16.5 and p["profit_eur"] == 83.5


def test_owners_are_isolated(conn):
    """La separación la impone Postgres (RLS) en la conexión de usuario."""
    from app.db import enter_scope, leave_scope

    conn.execute("INSERT INTO owners (id, name) VALUES (%s,'Otro')", (OTHER,))
    mine = mk(conn, name="Mio zzbiz")
    theirs = mk(conn, name="Suyo zzbiz", owner_id=OTHER)
    enter_scope(conn, OTHER)
    try:
        ids = [r["id"] for r in bz.portfolio(conn)]
        assert theirs in ids and mine not in ids
        with pytest.raises(ValueError):  # no ve el negocio del fundador: "inexistente"
            bz.transition(conn, mine, "validation", actor="user", reason="no es mío")
    finally:
        leave_scope(conn)


def test_same_idea_can_exist_for_different_owners(conn):
    conn.execute("INSERT INTO owners (id, name) VALUES (%s,'Otro')", (OTHER,))
    a, new_a = pl.add_opportunity(conn, "Idea compartida zzbiz")
    b, new_b = pl.add_opportunity(conn, "Idea compartida zzbiz", owner_id=OTHER)
    assert new_a and new_b and a != b


def test_approving_an_opportunity_launches_a_business_and_ceo_task(conn):
    conn.execute("INSERT INTO agents (id, department) VALUES ('ceo','central') ON CONFLICT DO NOTHING")
    opp, _ = pl.add_opportunity(conn, "Oportunidad aprobable zzflow")
    for st in ("research", "analysis", "validation"):
        pl.transition(conn, opp, st, actor="user")
    pl.transition(conn, opp, "approved", actor="user", reason="buena")
    b = conn.execute("SELECT id, status FROM businesses WHERE opportunity_id=%s", (opp,)).fetchone()
    assert b["status"] == "development"
    t = conn.execute("SELECT t.type, t.agent_id FROM tasks t JOIN goals g ON g.id=t.goal_id "
                     "WHERE g.business_id=%s", (b["id"],)).fetchone()
    assert (t["type"], t["agent_id"]) == ("business.plan", "ceo")


def test_sale_is_attributed_to_the_business(conn):
    from app import payments
    from app.intel import validation as v

    opp, _ = pl.add_opportunity(conn, "Oportunidad venta zzflow")
    b = bz.create_business(conn, name="Negocio venta zzflow", actor="user", opportunity_id=opp)
    exp = v.create_experiment(conn, opp, "h")
    payments.handle_stripe_event(conn, {"type": "checkout.session.completed", "data": {"object": {
        "id": "cs_zzflow", "payment_status": "paid", "currency": "eur", "amount_total": 1000,
        "total_details": {"amount_tax": 0}, "client_reference_id": exp}}})
    assert bz.pnl(conn, b)["revenue_eur"] == 10.0


def test_products_created_after_approval_belong_to_the_business(conn):
    from app.tools.registry import BUILTIN

    opp, _ = pl.add_opportunity(conn, "Oportunidad producto posterior zzflow")
    b = bz.create_business(conn, name="Negocio producto zzflow", actor="user", opportunity_id=opp)
    r = BUILTIN["product.save"].fn(conn, {"title": "Producto posterior", "kind": "guide",
                                          "price_eur": 9, "opportunity_id": opp}, {})
    row = conn.execute("SELECT business_id FROM products WHERE id=%s", (r["product_id"],)).fetchone()
    assert str(row["business_id"]) == b
