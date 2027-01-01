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
