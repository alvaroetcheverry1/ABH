import pytest

from app import checkout, deploy, landing, stripe_api
from app.intel import pipeline as pl
from app.tools.registry import BUILTIN


def fake_poster_factory(calls):
    def poster(path, data, key):
        calls.append((path, data))
        return {"products": {"id": "prod_1"}, "prices": {"id": "price_1"},
                "payment_links": {"id": "plink_1", "url": "https://buy.stripe.com/test_abc"}}[path]
    return poster


def setup_exp(conn, tmp_path, monkeypatch):
    monkeypatch.setattr(landing, "SITES_DIR", tmp_path)
    r = BUILTIN["product.save"].fn(conn, {"title": "Guia de precios freelance", "kind": "guide",
                                          "price_eur": 9.0}, {})
    opp, _ = pl.add_opportunity(conn, "Guia precios freelance opp unica")
    conn.execute("UPDATE products SET opportunity_id=%s WHERE id=%s", (opp, r["product_id"]))
    out = BUILTIN["landing.build"].fn(conn, {
        "product_id": r["product_id"], "headline": "Fija tus tarifas", "subheadline": "s",
        "benefits": ["primer beneficio claro", "segundo beneficio claro"]}, {})
    return out["experiment_id"]


def test_key_mode():
    assert stripe_api.key_mode("rk_live_x") == "live" and stripe_api.key_mode("sk_test_x") == "test"
    with pytest.raises(stripe_api.StripeError):
        stripe_api.key_mode("sk-proj-algo")


def test_payment_link_flow(monkeypatch):
    monkeypatch.setenv("STRIPE_API_KEY", "rk_test_abc")
    calls = []
    res = stripe_api.create_payment_link("Guia", 9.0, "exp-1", poster=fake_poster_factory(calls))
    assert res["live"] is False and res["url"].endswith("?client_reference_id=exp-1")
    assert calls[1][1]["unit_amount"] == 900 and calls[1][1]["currency"] == "eur"
    for bad in (0.1, 20000):
        with pytest.raises(stripe_api.StripeError):
            stripe_api.create_payment_link("G", bad, "e", poster=fake_poster_factory([]))


def test_no_key_fails_clearly(monkeypatch):
    monkeypatch.delenv("STRIPE_API_KEY", raising=False)
    with pytest.raises(stripe_api.StripeError):
        stripe_api.create_payment_link("G", 9.0, "e")


def test_attach_checkout_rebuilds_landing_with_buy_button(conn, tmp_path, monkeypatch):
    exp = setup_exp(conn, tmp_path, monkeypatch)
    from app import product_files

    monkeypatch.setattr(product_files, "SITES_DIR", tmp_path)
    pid = conn.execute("SELECT product_id FROM experiments WHERE id=%s", (exp,)).fetchone()["product_id"]
    conn.execute("UPDATE products SET quality_status='approved' WHERE id=%s", (pid,))
    BUILTIN["product.build_files"].fn(conn, {"product_id": pid, "format": "pdf",
                                             "content": "# Guía\n\n" + "contenido útil " * 60}, {})
    monkeypatch.setattr(checkout, "create_payment_link",
                        lambda t, p, e, success_url=None: {
                            "url": "https://buy.stripe.com/x?client_reference_id=" + e,
                            "live": False, "payment_link_id": "p"})
    res = checkout.attach_checkout(conn, exp, "user")
    html = (tmp_path / "guia-de-precios-freelance" / "index.html").read_text()
    assert "buy.stripe.com" in html and "waitlist" not in html.lower()
    assert res["live"] is False


def test_test_mode_links_are_never_published(conn, tmp_path, monkeypatch):
    exp = setup_exp(conn, tmp_path, monkeypatch)
    conn.execute("UPDATE experiments SET checkout_url='https://buy.stripe.com/t', "
                 "checkout_live=false WHERE id=%s", (exp,))
    with pytest.raises(deploy.DeployError, match="PRUEBAS"):
        deploy.publish_experiment(conn, exp, "user")
