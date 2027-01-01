import json

import pytest
from openpyxl import load_workbook

from app import checkout, landing, stripe_poll
from app import product_files as pf
from app.intel import pipeline as pl
from app.tools.registry import BUILTIN

GUIDE = "# Introducción\n\nTexto **importante** con *matiz*.\n\n## Pasos\n\n- Uno\n- Dos\n\n" + \
        ("Párrafo de contenido útil con tildes y eñes. " * 20)


@pytest.fixture()
def product(conn, tmp_path, monkeypatch):
    monkeypatch.setattr(landing, "SITES_DIR", tmp_path)
    monkeypatch.setattr(pf, "SITES_DIR", tmp_path)
    opp, _ = pl.add_opportunity(conn, "Opp entrega unica")
    art = BUILTIN["report.write"].fn(conn, {"title": "Guía", "body": GUIDE}, {"agent_id": "x"})
    r = BUILTIN["product.save"].fn(conn, {"title": "Guía de tarifas", "kind": "guide", "price_eur": 9,
                                          "locale": "es", "opportunity_id": opp,
                                          "artifact_ids": [art["artifact_id"]]}, {})
    return r["product_id"], tmp_path


def test_pdf_from_linked_report(conn, product):
    pid, base = product
    out = BUILTIN["product.build_files"].fn(conn, {"product_id": pid, "format": "pdf"}, {})
    row = conn.execute("SELECT files, delivery_token FROM products WHERE id=%s", (pid,)).fetchone()
    folder = base / "guia-de-tarifas" / "d" / row["delivery_token"]
    pdf = folder / out["files"][0]
    assert pdf.read_bytes()[:4] == b"%PDF" and out["size_kb"] > 1
    page = (folder / "index.html").read_text()
    assert "Gracias por tu compra" in page and "noindex" in page and out["files"][0] in page
    assert len(row["delivery_token"]) >= 30


def test_pdf_escapes_markup_and_rejects_thin_content(tmp_path):
    pf.markdown_to_pdf("T", "<script>x</script> " + "texto " * 100, tmp_path / "a.pdf")
    with pytest.raises(pf.FileError):
        pf.markdown_to_pdf("T", "muy corto", tmp_path / "b.pdf")


def test_xlsx_template(conn, product):
    pid, base = product
    spec = {"sheets": [{"name": "Presupuesto", "columns": ["Concepto", "Horas", "Tarifa", "Total"],
                        "rows": [["Diseño", 10, 40, "=B2*C2"], ["Revisión", 2, 40, "=B3*C3"]]}]}
    out = BUILTIN["product.build_files"].fn(conn, {"product_id": pid, "format": "xlsx",
                                                   "xlsx_spec": spec}, {})
    tok = conn.execute("SELECT delivery_token FROM products WHERE id=%s", (pid,)).fetchone()[
        "delivery_token"]
    wb = load_workbook(base / "guia-de-tarifas" / "d" / tok / out["files"][0])
    ws = wb["Presupuesto"]
    assert ws["D2"].value == "=B2*C2" and ws["A1"].font.bold


@pytest.mark.parametrize("spec", [{}, {"sheets": []},
                                  {"sheets": [{"name": "x", "columns": ["a"], "rows": [["=WEBSERVICE(\"http://x\")&[1]"]]}]}])
def test_bad_xlsx_specs_rejected(tmp_path, spec):
    with pytest.raises(pf.FileError):
        pf.spec_to_xlsx(spec, tmp_path / "x.xlsx")


def test_checkout_requires_files_and_redirects_to_delivery(conn, product, monkeypatch):
    pid, _ = product
    exp = BUILTIN["landing.build"].fn(conn, {"product_id": pid, "headline": "Fija tus tarifas",
                                             "benefits": ["beneficio uno real", "beneficio dos real"]},
                                      {})["experiment_id"]
    seen = {}
    monkeypatch.setattr(checkout, "create_payment_link",
                        lambda t, p, e, success_url=None: seen.update(url=success_url) or
                        {"url": "https://buy.stripe.com/x", "live": True})
    with pytest.raises(ValueError, match="revisión de calidad"):
        checkout.attach_checkout(conn, exp, "user")  # sin revisión no se vende
    conn.execute("UPDATE products SET quality_status='approved' WHERE id=%s", (pid,))
    with pytest.raises(ValueError, match="entregables"):
        checkout.attach_checkout(conn, exp, "user")
    BUILTIN["product.build_files"].fn(conn, {"product_id": pid, "format": "pdf"}, {})
    checkout.attach_checkout(conn, exp, "user")
    tok = conn.execute("SELECT delivery_token FROM products WHERE id=%s", (pid,)).fetchone()[
        "delivery_token"]
    assert seen["url"] == f"https://abe-landings.pages.dev/guia-de-tarifas/d/{tok}/"


def test_payment_link_sets_redirect(monkeypatch):
    from app import stripe_api

    monkeypatch.setenv("STRIPE_API_KEY", "rk_live_x")
    calls = []

    def poster(path, data, key):
        calls.append((path, data))
        return {"products": {"id": "p"}, "prices": {"id": "pr"},
                "payment_links": {"id": "pl", "url": "https://buy.stripe.com/a"}}[path]
    stripe_api.create_payment_link("G", 9, "e1", poster=poster, success_url="https://x.pages.dev/d/t/")
    link = dict(calls[2][1])
    assert link["after_completion[type]"] == "redirect" and link["metadata[source]"] == "abe"
    with pytest.raises(stripe_api.StripeError):
        stripe_api.create_payment_link("G", 9, "e1", poster=poster, success_url="http://inseguro")


def test_poller_initializes_then_processes_in_order(conn):
    from app.intel import validation as v

    conn.execute("DELETE FROM system_flags WHERE key='stripe_cursor'")
    assert stripe_poll.poll(conn, fetch=lambda *a: {"data": []}, key="rk_x") == {"initialized": 1}
    opp, _ = pl.add_opportunity(conn, "Opp poller unica")
    exp = v.create_experiment(conn, opp, "h")
    cursor = conn.execute("SELECT value FROM system_flags WHERE key='stripe_cursor'").fetchone()["value"]
    evs = [
        {"created": cursor + 20, "type": "charge.refunded", "data": {"object": {
            "id": "ch_p", "currency": "eur", "amount_refunded": 500, "payment_intent": "pi_p"}}},
        {"created": cursor + 10, "type": "checkout.session.completed", "data": {"object": {
            "id": "cs_p", "payment_status": "paid", "currency": "eur", "amount_total": 900,
            "total_details": {"amount_tax": 0}, "client_reference_id": exp, "payment_intent": "pi_p"}}},
    ]
    seen = {}

    def fetch(path, params, key):
        seen["params"] = params
        return {"data": evs}
    out = stripe_poll.poll(conn, fetch=fetch, key="rk_x")
    assert out["recorded"] == 2  # la venta antes que su reembolso, aunque lleguen desordenados
    assert ("created[gt]", str(cursor)) in seen["params"]
    new = conn.execute("SELECT value FROM system_flags WHERE key='stripe_cursor'").fetchone()["value"]
    assert new == cursor + 20
    assert stripe_poll.poll(conn, fetch=fetch, key="rk_x")["duplicate"] == 2  # idempotente
    assert json.dumps(new)


def test_book_strips_duplicate_numbers_and_parses_open_tables(tmp_path):
    from app.product_files import _body_flowables, _styles, build_book

    md = "| A | B\n|---|---\n| 1 | 2\n"
    flows = _body_flowables(md, _styles(), 400)
    assert any(type(f).__name__ == "Table" for f in flows)
    build_book("T", "S", "A", [("1. Primero", "## x\n\ntexto"), ("2) Segundo", "## y\n\ntexto")],
               tmp_path / "b.pdf")
    assert (tmp_path / "b.pdf").stat().st_size > 1000
