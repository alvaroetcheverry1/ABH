"""Recepción verificada de ventas (Lemon Squeezy; otros proveedores con otro adaptador).

Seguridad: la firma HMAC-SHA256 del cuerpo crudo se verifica con comparación de tiempo
constante; sin secreto configurado se rechaza todo. Cada evento es idempotente. No se guardan
datos personales del cliente (email, nombre, dirección): solo importes e identificadores.

Los ingresos se registran como verificados porque los confirma el procesador. Las comisiones se
estiman con una tarifa configurable hasta conciliar con las liquidaciones reales.
"""

import hashlib
import hmac
import json
from typing import Any

import psycopg

from .events import emit

USD_TO_EUR = 0.92
# Comisión estimada del procesador (verifica la tarifa vigente de tu proveedor).
FEE_PCT = 0.05
FEE_FIXED_EUR = 0.50


class InvalidSignature(Exception):
    pass


class BadPayload(Exception):
    pass


def verify_signature(secret: str, raw_body: bytes, signature: str | None) -> None:
    if not secret:
        raise InvalidSignature("secreto de webhook no configurado")
    if not signature:
        raise InvalidSignature("falta la firma")
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature.strip()):
        raise InvalidSignature("firma inválida")


def _eur(attrs: dict[str, Any], field: str) -> float:
    """Importe sin impuestos en EUR. El procesador envía céntimos."""
    cur = str(attrs.get("currency", "")).upper()
    if cur == "EUR":
        return float(attrs[field]) / 100
    usd = attrs.get(f"{field}_usd")
    if usd is None:
        raise BadPayload(f"moneda no soportada sin {field}_usd: {cur}")
    return float(usd) / 100 * USD_TO_EUR


def handle_event(conn: psycopg.Connection, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        name = payload["meta"]["event_name"]
        data = payload["data"]
        event_id = str(data["id"])
        attrs = data["attributes"]
    except (KeyError, TypeError) as exc:
        raise BadPayload("estructura de evento inesperada") from exc
    if name not in ("order_created", "order_refunded"):
        return {"status": "ignored", "event": name}

    custom = (payload["meta"].get("custom_data") or {})
    exp_id = custom.get("experiment_id")
    if exp_id:
        ok = conn.execute("SELECT 1 FROM experiments WHERE id::text=%s", (str(exp_id),)).fetchone()
        exp_id = str(exp_id) if ok else None

    if name == "order_created" and attrs.get("status") != "paid":
        return {"status": "ignored", "reason": f"pedido no pagado ({attrs.get('status')})"}

    amount = _eur(attrs, "refunded_amount" if name == "order_refunded" and "refunded_amount" in attrs
                  else "subtotal")
    row = conn.execute(
        "INSERT INTO payment_events (provider, event_id, event_name, experiment_id, amount_eur) "
        "VALUES ('lemonsqueezy',%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id",
        (event_id, name, exp_id, amount)).fetchone()
    if row is None:
        return {"status": "duplicate"}

    src = f"lemonsqueezy:{event_id}"
    if name == "order_created":
        conn.execute("INSERT INTO ledger_entries (kind, amount_eur, source, verified) "
                     "VALUES ('revenue',%s,%s,true)", (amount, src))
        fee = round(amount * FEE_PCT + FEE_FIXED_EUR, 4)
        conn.execute("INSERT INTO ledger_entries (kind, amount_eur, source, verified) "
                     "VALUES ('fee',%s,%s,true)", (-fee, src + ":fee_estimate"))
        if exp_id:
            conn.execute("INSERT INTO experiment_metrics (experiment_id, metric, value, verified) "
                         "VALUES (%s,'paid_orders',1,true)", (exp_id,))
            conn.execute("INSERT INTO experiment_metrics (experiment_id, metric, value, verified) "
                         "VALUES (%s,'revenue_eur',%s,true)", (exp_id, amount))
    else:
        conn.execute("INSERT INTO ledger_entries (kind, amount_eur, source, verified) "
                     "VALUES ('refund',%s,%s,true)", (-amount, src))
    emit(conn, f"payment.{name}", "payments", event_id=event_id, amount_eur=amount,
         experiment_id=exp_id)
    return {"status": "recorded", "event": name, "amount_eur": amount}


def parse_and_handle(conn: psycopg.Connection, secret: str, raw_body: bytes,
                     signature: str | None) -> dict[str, Any]:
    verify_signature(secret, raw_body, signature)
    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError as exc:
        raise BadPayload("JSON inválido") from exc
    return handle_event(conn, payload)


# ---------------------------------------------------------------------------------------
# Stripe
# ---------------------------------------------------------------------------------------
STRIPE_TOLERANCE_S = 300
# Comisión estimada (conservadora: tarjetas no europeas). Se concilia con las liquidaciones reales.
STRIPE_FEE_PCT = 0.0325
STRIPE_FEE_FIXED_EUR = 0.25


def business_for_experiment(conn: psycopg.Connection, exp_id: str | None) -> str | None:
    """El negocio al que pertenece la venta: el de la oportunidad del experimento."""
    if not exp_id:
        return None
    row = conn.execute(
        "SELECT b.id FROM experiments e JOIN businesses b ON b.opportunity_id = e.opportunity_id "
        "WHERE e.id=%s", (exp_id,)).fetchone()
    return str(row["id"]) if row else None


def verify_stripe_signature(secret: str, raw_body: bytes, header: str | None,
                            now: float | None = None) -> None:
    """Cabecera Stripe-Signature: t=<ts>,v1=<hmac>. HMAC-SHA256 de '<ts>.<cuerpo>'.
    Rechaza firmas ajenas y mensajes antiguos (protección contra reenvíos)."""
    import time

    if not secret:
        raise InvalidSignature("secreto de webhook no configurado")
    if not header:
        raise InvalidSignature("falta la firma")
    parts = [p.split("=", 1) for p in header.split(",") if "=" in p]
    ts = next((v for k, v in parts if k == "t"), None)
    sigs = [v for k, v in parts if k == "v1"]
    if not ts or not ts.isdigit() or not sigs:
        raise InvalidSignature("cabecera de firma malformada")
    if abs((now if now is not None else time.time()) - int(ts)) > STRIPE_TOLERANCE_S:
        raise InvalidSignature("firma caducada")
    expected = hmac.new(secret.encode(), f"{ts}.".encode() + raw_body, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(expected, s) for s in sigs):
        raise InvalidSignature("firma inválida")


def _stripe_net_eur(obj: dict[str, Any]) -> float | None:
    """Importe sin impuestos en EUR; None si la moneda no es EUR."""
    if str(obj.get("currency", "")).lower() != "eur":
        return None
    tax = ((obj.get("total_details") or {}).get("amount_tax")) or 0
    return (int(obj["amount_total"]) - int(tax)) / 100


def handle_stripe_event(conn: psycopg.Connection, event: dict[str, Any]) -> dict[str, Any]:
    try:
        etype = event["type"]
        obj = event["data"]["object"]
    except (KeyError, TypeError) as exc:
        raise BadPayload("estructura de evento inesperada") from exc

    if etype in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
        if obj.get("payment_status") != "paid":
            return {"status": "ignored", "reason": "pago no confirmado"}
        amount = _stripe_net_eur(obj)
        if amount is None:
            emit(conn, "payment.unsupported_currency", "payments", session=str(obj.get("id")),
                 currency=obj.get("currency"))
            return {"status": "ignored", "reason": "moneda no soportada"}
        exp_id = obj.get("client_reference_id") or (obj.get("metadata") or {}).get("experiment_id")
        if not exp_id or not conn.execute("SELECT 1 FROM experiments WHERE id::text=%s",
                                          (str(exp_id),)).fetchone():
            # Venta de la cuenta de Stripe que no viene de una landing del sistema: no es nuestra.
            return {"status": "ignored", "reason": "venta ajena al sistema"}
        sid = str(obj["id"])
        row = conn.execute(
            "INSERT INTO payment_events (provider, event_id, event_name, experiment_id, amount_eur,"
            " payment_ref) VALUES ('stripe',%s,'paid',%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id",
            (sid, exp_id, amount, obj.get("payment_intent"))).fetchone()
        if row is None:
            return {"status": "duplicate"}
        src = f"stripe:{sid}"
        biz = business_for_experiment(conn, exp_id)
        conn.execute("INSERT INTO ledger_entries (kind, amount_eur, source, verified, business_id) "
                     "VALUES ('revenue',%s,%s,true,%s)", (amount, src, biz))
        fee = round(amount * STRIPE_FEE_PCT + STRIPE_FEE_FIXED_EUR, 4)
        conn.execute("INSERT INTO ledger_entries (kind, amount_eur, source, verified, business_id) "
                     "VALUES ('fee',%s,%s,true,%s)", (-fee, src + ":fee_estimate", biz))
        if exp_id:
            conn.execute("INSERT INTO experiment_metrics (experiment_id, metric, value, verified) "
                         "VALUES (%s,'paid_orders',1,true)", (exp_id,))
            conn.execute("INSERT INTO experiment_metrics (experiment_id, metric, value, verified) "
                         "VALUES (%s,'revenue_eur',%s,true)", (exp_id, amount))
        emit(conn, "payment.paid", "payments", provider="stripe", amount_eur=amount,
             experiment_id=exp_id)
        return {"status": "recorded", "event": "paid", "amount_eur": amount}

    if etype == "charge.refunded":
        if str(obj.get("currency", "")).lower() != "eur":
            return {"status": "ignored", "reason": "moneda no soportada"}
        sale = conn.execute(
            "SELECT experiment_id FROM payment_events WHERE provider='stripe' AND event_name='paid' "
            "AND payment_ref=%s", (obj.get("payment_intent"),)).fetchone()
        if not obj.get("payment_intent") or sale is None:
            return {"status": "ignored", "reason": "reembolso de una venta ajena al sistema"}
        cumulative = int(obj.get("amount_refunded", 0))
        charge = str(obj["id"])
        prev = conn.execute(
            "SELECT COALESCE(MAX(split_part(event_id, ':', 2)::bigint), 0) AS m "
            "FROM payment_events WHERE provider='stripe' AND event_name='refunded' "
            "AND event_id LIKE %s", (charge + ":%",)).fetchone()["m"]
        delta = (cumulative - int(prev)) / 100
        if delta <= 0:
            return {"status": "duplicate"}
        row = conn.execute(
            "INSERT INTO payment_events (provider, event_id, event_name, amount_eur) "
            "VALUES ('stripe',%s,'refunded',%s) ON CONFLICT DO NOTHING RETURNING id",
            (f"{charge}:{cumulative}", delta)).fetchone()
        if row is None:
            return {"status": "duplicate"}
        biz = business_for_experiment(conn, str(sale["experiment_id"]) if sale["experiment_id"]
                                      else None)
        conn.execute("INSERT INTO ledger_entries (kind, amount_eur, source, verified, business_id) "
                     "VALUES ('refund',%s,%s,true,%s)", (-delta, f"stripe:{charge}", biz))
        emit(conn, "payment.refunded", "payments", provider="stripe", amount_eur=delta)
        return {"status": "recorded", "event": "refunded", "amount_eur": delta}

    return {"status": "ignored", "event": etype}


def parse_and_handle_stripe(conn: psycopg.Connection, secret: str, raw_body: bytes,
                            header: str | None) -> dict[str, Any]:
    verify_stripe_signature(secret, raw_body, header)
    try:
        event = json.loads(raw_body)
    except json.JSONDecodeError as exc:
        raise BadPayload("JSON inválido") from exc
    return handle_stripe_event(conn, event)
