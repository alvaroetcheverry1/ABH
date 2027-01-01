import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

from app import budget, payments
from app.config import settings
from app.intel import pipeline as pl
from app.intel import validation as v
from app.main import app

SECRET = "whsec_test"


def sign(body: bytes, secret=SECRET) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def order(event_id="1", exp=None, status="paid", name="order_created", subtotal=2000):
    return {"meta": {"event_name": name, "custom_data": {"experiment_id": exp} if exp else {}},
            "data": {"id": event_id, "attributes": {
                "status": status, "currency": "EUR", "subtotal": subtotal, "total": subtotal + 420,
                "user_email": "cliente@example.com"}}}


def body(p) -> bytes:
    return json.dumps(p).encode()


def test_signature_rules():
    b = b'{"a":1}'
    payments.verify_signature(SECRET, b, sign(b))
    with pytest.raises(payments.InvalidSignature):
        payments.verify_signature(SECRET, b, sign(b, "otro"))
    with pytest.raises(payments.InvalidSignature):
        payments.verify_signature(SECRET, b, None)
    with pytest.raises(payments.InvalidSignature):
        payments.verify_signature("", b, sign(b, ""))  # sin secreto configurado: rechaza todo


def test_paid_order_records_verified_revenue_fee_and_metric(conn):
    opp, _ = pl.add_opportunity(conn, "Opp pagos unica abc")
    exp = v.create_experiment(conn, opp, "h")
    conn.execute("DELETE FROM ledger_entries WHERE source LIKE 'lemonsqueezy:t1%'")
    r = payments.handle_event(conn, order("t1", exp))
    assert r["status"] == "recorded" and r["amount_eur"] == 20.0
    rows = conn.execute("SELECT kind, amount_eur, verified FROM ledger_entries "
                        "WHERE source LIKE 'lemonsqueezy:t1%' ORDER BY id").fetchall()
    assert [(x["kind"], float(x["amount_eur"]), x["verified"]) for x in rows] == [
        ("revenue", 20.0, True), ("fee", -1.5, True)]  # 5 % de 20 + 0,50
    orders = conn.execute("SELECT value, verified FROM experiment_metrics WHERE experiment_id=%s "
                          "AND metric='paid_orders'", (exp,)).fetchone()
    assert float(orders["value"]) == 1 and orders["verified"]


def test_events_are_idempotent(conn):
    assert payments.handle_event(conn, order("t2"))["status"] == "recorded"
    assert payments.handle_event(conn, order("t2"))["status"] == "duplicate"
    n = conn.execute("SELECT count(*) AS n FROM ledger_entries WHERE source='lemonsqueezy:t2'"
                     ).fetchone()["n"]
    assert n == 1


def test_unpaid_and_unknown_events_are_ignored(conn):
    assert payments.handle_event(conn, order("t3", status="pending"))["status"] == "ignored"
    assert payments.handle_event(conn, order("t3", name="subscription_updated"))["status"] == "ignored"


def test_no_personal_data_is_stored(conn):
    payments.handle_event(conn, order("t4"))
    cols = [r["column_name"] for r in conn.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name='payment_events'"
    ).fetchall()]
    assert not any(c in cols for c in ("email", "payload", "name", "customer"))


def test_refund_reduces_budget_bonus(conn):
    conn.execute("DELETE FROM ledger_entries WHERE kind IN ('revenue','fee','refund')")
    budget.set_policy(conn, 0.5, 300)
    payments.handle_event(conn, order("t5", subtotal=10000))
    before = budget.effective_cap(conn, 30)["cap_eur"]
    payments.handle_event(conn, {**order("t5", name="order_refunded", subtotal=10000),
                                 "data": {"id": "t5", "attributes": {
                                     "currency": "EUR", "subtotal": 10000, "status": "refunded"}}})
    assert budget.effective_cap(conn, 30)["cap_eur"] < before


def test_unsupported_currency_is_rejected(conn):
    p = order("t6")
    p["data"]["attributes"]["currency"] = "GBP"
    with pytest.raises(payments.BadPayload):
        payments.handle_event(conn, p)


def test_http_endpoint_requires_valid_signature(monkeypatch):
    monkeypatch.setattr(settings, "lemonsqueezy_webhook_secret", SECRET)
    c = TestClient(app)
    b = body(order("http1", status="pending"))
    assert c.post("/webhooks/lemonsqueezy", content=b).status_code == 401
    assert c.post("/webhooks/lemonsqueezy", content=b, headers={"X-Signature": "mal"}
                  ).status_code == 401
    ok = c.post("/webhooks/lemonsqueezy", content=b, headers={"X-Signature": sign(b)})
    assert ok.status_code == 200 and ok.json()["status"] == "ignored"
    monkeypatch.setattr(settings, "lemonsqueezy_webhook_secret", "")
    assert c.post("/webhooks/lemonsqueezy", content=b, headers={"X-Signature": sign(b, "")}
                  ).status_code == 401
