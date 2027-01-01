import hashlib
import hmac
import json
import time

import pytest
from fastapi.testclient import TestClient

from app import budget, payments
from app.config import settings
from app.intel import pipeline as pl
from app.intel import validation as v
from app.main import app

SEC = "whsec_test"


def header(body: bytes, secret=SEC, ts=None) -> str:
    ts = int(time.time()) if ts is None else ts
    sig = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={ts},v1={sig}"


def session(sid="cs_1", exp=None, total=2420, tax=420, status="paid", cur="eur"):
    return {"type": "checkout.session.completed", "data": {"object": {
        "id": sid, "payment_status": status, "currency": cur, "amount_total": total,
        "total_details": {"amount_tax": tax}, "client_reference_id": exp,
        "customer_details": {"email": "nadie@example.com"}}}}


def test_signature_rules():
    b = b"{}"
    payments.verify_stripe_signature(SEC, b, header(b))
    for bad in (None, "", "t=1", header(b, "otro"), header(b, ts=int(time.time()) - 1000),
                "t=abc,v1=00"):
        with pytest.raises(payments.InvalidSignature):
            payments.verify_stripe_signature(SEC, b, bad)
    with pytest.raises(payments.InvalidSignature):
        payments.verify_stripe_signature("", b, header(b, ""))


def test_body_tampering_is_detected():
    h = header(b'{"a":1}')
    with pytest.raises(payments.InvalidSignature):
        payments.verify_stripe_signature(SEC, b'{"a":2}', h)


def test_paid_session_records_net_of_tax_fee_and_metric(conn):
    opp, _ = pl.add_opportunity(conn, "Opp stripe unica xyz")
    exp = v.create_experiment(conn, opp, "h")
    r = payments.handle_stripe_event(conn, session("cs_a", exp))
    assert r["amount_eur"] == 20.0  # 24,20 € con IVA → 20 € netos
    rows = conn.execute("SELECT kind, amount_eur FROM ledger_entries WHERE source LIKE 'stripe:cs_a%' "
                        "ORDER BY id").fetchall()
    assert [(x["kind"], float(x["amount_eur"])) for x in rows] == [("revenue", 20.0), ("fee", -0.9)]
    m = conn.execute("SELECT value, verified FROM experiment_metrics WHERE experiment_id=%s "
                     "AND metric='paid_orders'", (exp,)).fetchone()
    assert float(m["value"]) == 1 and m["verified"]


def test_duplicates_unpaid_and_foreign_currency(conn):
    assert payments.handle_stripe_event(conn, session("cs_b"))["status"] == "recorded"
    assert payments.handle_stripe_event(conn, session("cs_b"))["status"] == "duplicate"
    assert payments.handle_stripe_event(conn, session("cs_c", status="unpaid"))["status"] == "ignored"
    r = payments.handle_stripe_event(conn, session("cs_d", cur="usd"))
    assert r["status"] == "ignored"
    assert conn.execute("SELECT count(*) AS n FROM ledger_entries WHERE source LIKE 'stripe:cs_d%'"
                        ).fetchone()["n"] == 0


def test_async_payment_is_not_double_counted(conn):
    payments.handle_stripe_event(conn, session("cs_e"))
    second = {**session("cs_e"), "type": "checkout.session.async_payment_succeeded"}
    assert payments.handle_stripe_event(conn, second)["status"] == "duplicate"


def test_partial_refunds_are_counted_as_deltas(conn):
    def refund(cum):
        return {"type": "charge.refunded", "data": {"object": {
            "id": "ch_1", "currency": "eur", "amount_refunded": cum}}}
    assert payments.handle_stripe_event(conn, refund(500))["amount_eur"] == 5.0
    assert payments.handle_stripe_event(conn, refund(500))["status"] == "duplicate"
    assert payments.handle_stripe_event(conn, refund(1200))["amount_eur"] == 7.0
    total = conn.execute("SELECT SUM(amount_eur) AS s FROM ledger_entries WHERE source='stripe:ch_1'"
                         ).fetchone()["s"]
    assert float(total) == -12.0


def test_refund_lowers_reinvestment_cap(conn):
    conn.execute("DELETE FROM ledger_entries WHERE kind IN ('revenue','fee','refund')")
    budget.set_policy(conn, 0.5, 300)
    payments.handle_stripe_event(conn, session("cs_f", total=10000, tax=0))
    before = budget.effective_cap(conn, 30)["cap_eur"]
    payments.handle_stripe_event(conn, {"type": "charge.refunded", "data": {"object": {
        "id": "ch_2", "currency": "eur", "amount_refunded": 10000}}})
    assert budget.effective_cap(conn, 30)["cap_eur"] < before


def test_no_personal_data_stored(conn):
    payments.handle_stripe_event(conn, session("cs_g"))
    cols = {r["column_name"] for r in conn.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name='payment_events'"
    ).fetchall()}
    assert not cols & {"email", "payload", "name", "customer"}


def test_http_endpoint(monkeypatch):
    monkeypatch.setattr(settings, "stripe_webhook_secret", SEC)
    c = TestClient(app)
    b = json.dumps({"type": "payment_intent.created", "data": {"object": {}}}).encode()
    assert c.post("/webhooks/stripe", content=b).status_code == 401
    assert c.post("/webhooks/stripe", content=b, headers={"Stripe-Signature": "t=1,v1=x"}
                  ).status_code == 401
    ok = c.post("/webhooks/stripe", content=b, headers={"Stripe-Signature": header(b)})
    assert ok.status_code == 200 and ok.json()["status"] == "ignored"
    monkeypatch.setattr(settings, "stripe_webhook_secret", "")
    assert c.post("/webhooks/stripe", content=b, headers={"Stripe-Signature": header(b, "")}
                  ).status_code == 401
