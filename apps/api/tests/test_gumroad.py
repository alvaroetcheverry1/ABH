import pytest

from app import gumroad as gr
from app import landing
from app import product_files as pf
from app.intel import pipeline as pl
from app.tools.registry import BUILTIN

GUIDE = "# Guía\n\n" + "Contenido útil para freelancers. " * 30


@pytest.fixture()
def product(conn, tmp_path, monkeypatch):
    for mod in (landing, pf, gr):
        monkeypatch.setattr(mod, "SITES_DIR", tmp_path)
    opp, _ = pl.add_opportunity(conn, "Opp gumroad unica")
    from app.businesses import create_business

    biz = create_business(conn, name="Negocio gumroad", actor="user", opportunity_id=opp)
    r = BUILTIN["product.save"].fn(conn, {"title": "Guía de cobros", "kind": "guide", "price_eur": 12,
                                          "opportunity_id": opp}, {})
    BUILTIN["product.build_files"].fn(conn, {"product_id": r["product_id"], "format": "pdf",
                                             "content": GUIDE}, {})
    conn.execute("UPDATE products SET quality_status='approved' WHERE id=%s", (r["product_id"],))
    return r["product_id"], biz


def test_publish_sends_files_and_records(conn, product):
    pid, _ = product
    seen = {}

    def runner(args):
        seen["args"] = args
        return {"product": {"id": "gr_1", "short_url": "https://gum.co/x", "published": True}}
    out = gr.publish_product(conn, pid, "user", runner=runner)
    a = seen["args"]
    assert a[:2] == ["products", "create"] and "--file" in a and "--draft" not in a
    assert a[a.index("--price") + 1] == "12.00" and a[a.index("--currency") + 1] == "eur"
    assert a[a.index("--type") + 1] == "ebook"
    assert out["url"] == "https://gum.co/x"
    row = conn.execute("SELECT gumroad_id, status FROM products WHERE id=%s", (pid,)).fetchone()
    assert (row["gumroad_id"], row["status"]) == ("gr_1", "published")
    assert gr.publish_product(conn, pid, "user", runner=runner)["status"] == "ya_publicado"


def test_publish_requires_files(conn, tmp_path, monkeypatch):
    monkeypatch.setattr(landing, "SITES_DIR", tmp_path)
    r = BUILTIN["product.save"].fn(conn, {"title": "Sin archivos", "kind": "guide", "price_eur": 9}, {})
    conn.execute("UPDATE products SET quality_status='approved' WHERE id=%s", (r["product_id"],))
    with pytest.raises(gr.GumroadError, match="entregables"):
        gr.publish_product(conn, r["product_id"], "user", runner=lambda a: {})


def test_agent_publish_needs_human_approval(conn):
    from app import policy

    conn.execute("INSERT INTO tool_grants (agent_id, tool_id) VALUES ('product.reviewer', "
                 "'gumroad.publish') ON CONFLICT DO NOTHING")
    d = policy.evaluate(conn, agent_id="product.reviewer", tool_id="gumroad.publish", action="call",
                        effect=BUILTIN["gumroad.publish"].effect)
    assert d.decision == "needs_approval"


def _publish(conn, pid):
    gr.publish_product(conn, pid, "user",
                       runner=lambda a: {"product": {"id": "gr_s", "short_url": "u", "published": True}})


def test_sales_recorded_once_attributed_and_foreign_ignored(conn, product):
    pid, biz = product
    _publish(conn, pid)
    from app.businesses import pnl

    sales = {"sales": [
        {"id": "s1", "product_id": "gr_s", "price": 1200, "currency": "eur", "gumroad_fee": 150},
        {"id": "s2", "product_id": "otro_producto", "price": 5000, "currency": "eur"},
    ]}
    monkey_env = {"GUMROAD_ACCESS_TOKEN": "t"}
    import os
    old = os.environ.get("GUMROAD_ACCESS_TOKEN")
    os.environ.update(monkey_env)
    try:
        assert gr.poll_sales(conn, runner=lambda a: sales) == {"recorded": 1, "ignored": 1}
        assert gr.poll_sales(conn, runner=lambda a: sales) == {"duplicate": 1, "ignored": 1}
    finally:
        if old is None:
            os.environ.pop("GUMROAD_ACCESS_TOKEN")
        else:
            os.environ["GUMROAD_ACCESS_TOKEN"] = old
    p = pnl(conn, biz)
    assert p["revenue_eur"] == 12.0 and p["fees_eur"] == 1.5


def test_refund_is_recorded_once(conn, product):
    pid, biz = product
    _publish(conn, pid)
    sale = {"id": "s3", "product_id": "gr_s", "price": 1000, "currency": "eur", "gumroad_fee": 100}
    gr.record_sale(conn, sale)
    refunded = {**sale, "refunded": True}
    assert gr.record_sale(conn, refunded) == "recorded"
    assert gr.record_sale(conn, refunded) == "duplicate"
    from app.businesses import pnl

    assert pnl(conn, biz)["refunds_eur"] == 10.0


def test_non_euro_sales_ignored(conn, product):
    pid, _ = product
    _publish(conn, pid)
    assert gr.record_sale(conn, {"id": "s4", "product_id": "gr_s", "price": 900,
                                 "currency": "usd"}) == "ignored"


def test_run_hides_token_in_errors(monkeypatch):
    monkeypatch.setenv("GUMROAD_ACCESS_TOKEN", "secreto123")
    monkeypatch.setattr(gr, "_cli", lambda: "/bin/sh")

    class P:
        returncode = 1
        stdout = '{"error": {"message": "token secreto123 invalido"}}'
        stderr = ""
    monkeypatch.setattr(gr.subprocess, "run", lambda *a, **k: P())
    with pytest.raises(gr.GumroadError) as e:
        gr.run(["user"])
    assert "secreto123" not in str(e.value) and "***" in str(e.value)


def test_unreviewed_product_cannot_be_sold_on_gumroad(conn, product):
    pid, _ = product
    conn.execute("UPDATE products SET quality_status='pending' WHERE id=%s", (pid,))
    with pytest.raises(gr.GumroadError, match="revisión de calidad"):
        gr.publish_product(conn, pid, "user", runner=lambda a: {})
