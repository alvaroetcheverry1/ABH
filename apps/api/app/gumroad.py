"""Gumroad mediante su herramienta oficial (gumroad CLI, verificada por suma SHA-256).

- Publicar es una acción CONDICIONADA (aprobación humana): el token da control total de la tienda.
- El sistema no expone reembolsos, borrados ni emails a clientes.
- Las ventas se leen periódicamente y solo cuentan las de productos publicados por el sistema.
"""

import json
import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg

from .audit import write_audit
from .config import settings  # noqa: F401  (carga .env al entorno)
from .events import emit
from .landing import SITES_DIR
from .owners import FOUNDER_ID

KINDS = {"guide": "ebook", "ebook": "ebook", "template": "digital", "course": "digital",
         "software": "digital", "other": "digital"}
# Estimación conservadora hasta conciliar con la liquidación real de Gumroad.
FEE_PCT_ESTIMATE = 0.12
FEE_FIXED_EUR_ESTIMATE = 0.50
INTERVAL_S = 600


class GumroadError(Exception):
    pass


def _cli() -> str:
    path = shutil.which("gumroad") or str(Path.home() / ".local/bin/gumroad")
    if not Path(path).exists():
        raise GumroadError("La herramienta gumroad no está instalada")
    return path


def run(args: list[str], timeout: int = 300) -> dict[str, Any]:
    token = os.environ.get("GUMROAD_ACCESS_TOKEN", "")
    if not token:
        raise GumroadError("Falta GUMROAD_ACCESS_TOKEN")
    env = {"PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("HOME", ""),
           "GUMROAD_ACCESS_TOKEN": token}
    p = subprocess.run([_cli(), *args, "--json", "--no-input"], capture_output=True, text=True,
                       timeout=timeout, env=env, check=False)
    out = (p.stdout or "").strip()
    try:
        data = json.loads(out) if out else {}
    except json.JSONDecodeError as exc:
        raise GumroadError(f"Respuesta inesperada de Gumroad: {out[:200]}") from exc
    if p.returncode != 0 or (isinstance(data, dict) and data.get("error")):
        err = data.get("error") if isinstance(data, dict) else None
        msg = err.get("message") if isinstance(err, dict) else (err or p.stderr[-300:])
        raise GumroadError(f"Gumroad: {str(msg).replace(token, '***')[:300]}")
    return data


def publish_product(conn: psycopg.Connection, product_id: str, actor: str,
                    runner: Callable[[list[str]], dict[str, Any]] = run) -> dict[str, Any]:
    """Crea el producto en Gumroad con su archivo y lo publica. El llamador aporta la aprobación."""
    p = conn.execute("SELECT * FROM products WHERE id=%s", (product_id,)).fetchone()
    if p is None:
        raise GumroadError("Producto inexistente")
    if str(p["owner_id"]) != FOUNDER_ID:
        raise GumroadError("La tienda de Gumroad es del fundador: otros usuarios necesitan la suya")
    if p["gumroad_id"]:
        return {"gumroad_id": p["gumroad_id"], "url": p["gumroad_url"], "status": "ya_publicado"}
    if p["quality_status"] != "approved":
        raise GumroadError("El producto no ha superado la revisión de calidad: no se puede vender")
    if not p["files"] or not p["delivery_token"]:
        raise GumroadError("El producto no tiene archivos entregables")
    from .editorial import missing_deliverables

    if missing := missing_deliverables(p):
        raise GumroadError(f"Faltan entregables prometidos: {missing}")
    if float(p["price_eur"]) < 1:
        raise GumroadError("Precio demasiado bajo para publicar (mínimo 1 €)")
    from .landing import slugify

    folder = (SITES_DIR / slugify(p["title"]) / "d" / p["delivery_token"]).resolve()
    if SITES_DIR.resolve() not in folder.parents:
        raise GumroadError("Ruta de archivos no permitida")
    args = ["products", "create", "--name", p["title"][:200], "--price", f"{float(p['price_eur']):.2f}",
            "--currency", "eur", "--type", KINDS.get(p["kind"], "digital"),
            "--description", (p["description"] or p["title"])[:4000]]
    for f in p["files"]:
        path = folder / f
        if not path.is_file():
            raise GumroadError(f"Falta el archivo {f}")
        args += ["--file", str(path), "--file-name", f]
    data = runner(args)
    prod = data.get("product") or {}
    gid, url = prod.get("id"), prod.get("short_url") or prod.get("url")
    if not gid:
        raise GumroadError("Gumroad no devolvió el producto creado")
    conn.execute("UPDATE products SET gumroad_id=%s, gumroad_url=%s, published_at=now(), "
                 "status='published' WHERE id=%s", (gid, url, product_id))
    write_audit(conn, actor=actor, tool="gumroad.publish", action="publish", decision="allowed",
                input_={"product_id": product_id, "gumroad_id": gid,
                        "published": prod.get("published")})
    emit(conn, "gumroad.published", actor, product_id=product_id, url=url,
         warning=data.get("warning"))
    return {"gumroad_id": gid, "url": url, "published": prod.get("published"),
            "warning": data.get("warning")}


def _eur(cents: Any) -> float:
    return round(int(cents or 0) / 100, 2)


def record_sale(conn: psycopg.Connection, sale: dict[str, Any]) -> str:
    """Idempotente. Ignora ventas de productos que no ha publicado el sistema."""
    prod = conn.execute("SELECT id, business_id FROM products WHERE gumroad_id=%s",
                        (sale.get("product_id"),)).fetchone()
    if prod is None:
        return "ignored"
    if str(sale.get("currency", sale.get("currency_symbol", ""))).lower() not in ("eur", "€"):
        emit(conn, "payment.unsupported_currency", "payments", provider="gumroad",
             currency=sale.get("currency"))
        return "ignored"
    sid = str(sale["id"])
    exp = conn.execute("SELECT id FROM experiments WHERE product_id=%s ORDER BY started_at DESC "
                       "LIMIT 1", (prod["id"],)).fetchone()
    amount = _eur(sale.get("price"))
    biz = prod["business_id"]
    new = conn.execute(
        "INSERT INTO payment_events (provider, event_id, event_name, experiment_id, amount_eur,"
        " payment_ref) VALUES ('gumroad',%s,'paid',%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id",
        (sid, exp["id"] if exp else None, amount, sid)).fetchone()
    status = "duplicate"
    if new:
        src = f"gumroad:{sid}"
        conn.execute("INSERT INTO ledger_entries (kind, amount_eur, source, verified, business_id) "
                     "VALUES ('revenue',%s,%s,true,%s)", (amount, src, biz))
        fee_known = sale.get("gumroad_fee")
        fee = _eur(fee_known) if fee_known is not None else round(
            amount * FEE_PCT_ESTIMATE + FEE_FIXED_EUR_ESTIMATE, 2)
        conn.execute("INSERT INTO ledger_entries (kind, amount_eur, source, verified, business_id) "
                     "VALUES ('fee',%s,%s,true,%s)",
                     (-fee, src + (":fee" if fee_known is not None else ":fee_estimate"), biz))
        if exp:
            conn.execute("INSERT INTO experiment_metrics (experiment_id, metric, value, verified) "
                         "VALUES (%s,'paid_orders',1,true), (%s,'revenue_eur',%s,true)",
                         (exp["id"], exp["id"], amount))
        emit(conn, "payment.paid", "payments", provider="gumroad", amount_eur=amount)
        status = "recorded"
    if sale.get("refunded") or sale.get("partially_refunded"):
        refunded = _eur(sale.get("amount_refunded_cents", sale.get("price"))) \
            if sale.get("refunded") else _eur(sale.get("amount_refunded_cents"))
        r = conn.execute(
            "INSERT INTO payment_events (provider, event_id, event_name, amount_eur, payment_ref) "
            "VALUES ('gumroad',%s,'refunded',%s,%s) ON CONFLICT DO NOTHING RETURNING id",
            (f"{sid}:{int(refunded * 100)}", refunded, sid)).fetchone()
        if r and refunded > 0:
            prev = conn.execute(
                "SELECT COALESCE(SUM(-amount_eur),0) AS s FROM ledger_entries WHERE kind='refund' "
                "AND source=%s", (f"gumroad:{sid}",)).fetchone()["s"]
            delta = round(refunded - float(prev), 2)
            if delta > 0:
                conn.execute("INSERT INTO ledger_entries (kind, amount_eur, source, verified, "
                             "business_id) VALUES ('refund',%s,%s,true,%s)",
                             (-delta, f"gumroad:{sid}", biz))
                emit(conn, "payment.refunded", "payments", provider="gumroad", amount_eur=delta)
                status = "recorded"
    return status


def poll_sales(conn: psycopg.Connection,
               runner: Callable[[list[str]], dict[str, Any]] = run) -> dict[str, int]:
    if not os.environ.get("GUMROAD_ACCESS_TOKEN") or not conn.execute(
            "SELECT 1 FROM products WHERE gumroad_id IS NOT NULL LIMIT 1").fetchone():
        return {"skipped": 1}
    since = conn.execute("SELECT min(published_at)::date AS d FROM products "
                         "WHERE gumroad_id IS NOT NULL").fetchone()["d"]
    data = runner(["sales", "list", "--after", since.isoformat()])
    counts: dict[str, int] = {}
    for sale in data.get("sales", []):
        st = record_sale(conn, sale)
        counts[st] = counts.get(st, 0) + 1
    return counts
