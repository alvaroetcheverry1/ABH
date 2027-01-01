"""Recoge ventas y reembolsos consultando la API de Stripe cada pocos minutos.

Sustituye al webhook mientras no haya una dirección pública (el sistema vive en un Mac). Cada
evento se procesa con la misma lógica idempotente que el webhook, así que usar ambos a la vez no
duplica nada. Necesita permiso de lectura sobre Events en la clave restringida.
"""

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

import psycopg

from .config import settings  # noqa: F401  (carga .env al entorno)
from .events import emit
from .payments import handle_stripe_event

TYPES = ["checkout.session.completed", "checkout.session.async_payment_succeeded",
         "charge.refunded"]
INTERVAL_S = 300


def _get(path: str, params: list[tuple[str, str]], key: str) -> dict[str, Any]:
    url = f"https://api.stripe.com/v1/{path}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}"})
    return json.load(urllib.request.urlopen(req, timeout=30))


def _cursor(conn: psycopg.Connection) -> int | None:
    row = conn.execute("SELECT value FROM system_flags WHERE key='stripe_cursor'").fetchone()
    return int(row["value"]) if row else None


def _set_cursor(conn: psycopg.Connection, ts: int) -> None:
    conn.execute("INSERT INTO system_flags (key, value) VALUES ('stripe_cursor', %s) "
                 "ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value, updated_at=now()",
                 (json.dumps(ts),))


def poll(conn: psycopg.Connection, fetch: Callable[..., dict[str, Any]] = _get,
         key: str | None = None) -> dict[str, int]:
    key = key or os.environ.get("STRIPE_API_KEY", "")
    if not key:
        return {"skipped": 1}
    cursor = _cursor(conn)
    if cursor is None:
        # Primera vez: solo a partir de ahora (no se importan ventas antiguas de la cuenta).
        import time

        _set_cursor(conn, int(time.time()))
        return {"initialized": 1}
    params = [("created[gt]", str(cursor)), ("limit", "100")] + [("types[]", t) for t in TYPES]
    try:
        data = fetch("events", params, key)
    except urllib.error.HTTPError as exc:
        emit(conn, "payment.poll_error", "payments", status=exc.code)
        return {"error": exc.code}
    counts = {"recorded": 0, "ignored": 0, "duplicate": 0}
    newest = cursor
    for ev in sorted(data.get("data", []), key=lambda e: e["created"]):  # en orden cronológico
        res = handle_stripe_event(conn, ev)
        counts[res["status"]] = counts.get(res["status"], 0) + 1
        newest = max(newest, int(ev["created"]))
    if newest > cursor:
        _set_cursor(conn, newest)
    return counts
