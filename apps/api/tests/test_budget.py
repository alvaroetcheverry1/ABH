import pytest

from app import budget
from app.llm.router import BudgetExceeded, ModelRouter


def money(conn, amount, kind="revenue", verified=True):
    conn.execute("INSERT INTO ledger_entries (kind, amount_eur, source, verified) "
                 "VALUES (%s,%s,'test',%s)", (kind, amount, verified))


@pytest.fixture()
def pol(conn):
    budget.set_policy(conn, 0.5, 300)
    # neutraliza ingresos reales de la base de desarrollo
    conn.execute("DELETE FROM ledger_entries WHERE kind IN ('revenue','fee','refund')")


def test_no_revenue_means_base_cap(conn, pol):
    assert budget.effective_cap(conn, 30)["cap_eur"] == 30


def test_verified_revenue_raises_cap_by_pct(conn, pol):
    money(conn, 100)
    c = budget.effective_cap(conn, 30)
    assert c["bonus_eur"] == 50 and c["cap_eur"] == 80


def test_unverified_revenue_never_counts(conn, pol):
    money(conn, 1000, verified=False)
    assert budget.effective_cap(conn, 30)["cap_eur"] == 30


def test_fees_and_refunds_reduce_the_base(conn, pol):
    money(conn, 100)
    money(conn, -10, "fee")
    money(conn, -40, "refund")
    assert budget.effective_cap(conn, 30)["bonus_eur"] == 25


def test_ceiling_limits_growth(conn, pol):
    budget.set_policy(conn, 1.0, 100)
    money(conn, 5000)
    c = budget.effective_cap(conn, 30)
    assert c["cap_eur"] == 100 and c["capped_by_ceiling"]


def test_policy_validation_and_audit(conn):
    with pytest.raises(ValueError):
        budget.set_policy(conn, 1.5, 100)
    budget.set_policy(conn, 0.3, 200)
    row = conn.execute("SELECT action FROM audit_log WHERE tool='budget' ORDER BY id DESC LIMIT 1"
                       ).fetchone()
    assert row["action"] == "set_reinvestment"


def test_router_uses_dynamic_cap(conn, pol):
    """Con ingresos verificados el router permite gastar más allá del tope base."""
    from types import SimpleNamespace

    cfg = {"usd_to_eur": 1.0, "tiers": {"paid": [{"model": "p/m", "free": False}]}}
    resp = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="x"))],
                           usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1))
    r = ModelRouter(cfg, lambda **_: resp, lambda _r: 5.0, None, env={}, policy_fn=lambda c: "fallback")
    spent = r.month_spend(conn)
    from app import config
    config.settings.monthly_cap_eur = spent + 1  # base: 1 € de margen
    try:
        r.complete(conn, [{"role": "user", "content": "hi"}], ["paid"])  # gasta 5 €
        with pytest.raises(BudgetExceeded):
            r.complete(conn, [{"role": "user", "content": "hi"}], ["paid"])
        money(conn, 100)  # entra dinero verificado: +50 €
        r.complete(conn, [{"role": "user", "content": "hi"}], ["paid"])
    finally:
        config.settings.monthly_cap_eur = 30.0
