"""Presupuesto mensual con reinversión.

tope efectivo = tope base + pct × ingresos netos VERIFICADOS de los últimos 30 días,
limitado por un techo (max_cap_eur) que solo cambia una persona.

Solo cuentan ingresos verificados (confirmados por la pasarela), descontando comisiones y
devoluciones. Las previsiones y los ingresos sin verificar nunca aumentan el presupuesto.
"""

import json
from typing import Any

import psycopg

from .audit import write_audit
from .config import settings
from .events import emit

DEFAULT_POLICY = {"pct": 0.5, "max_cap_eur": 300.0}


def get_policy(conn: psycopg.Connection) -> dict[str, float]:
    row = conn.execute("SELECT value FROM system_flags WHERE key='reinvestment'").fetchone()
    return {**DEFAULT_POLICY, **(row["value"] if row else {})}


def set_policy(conn: psycopg.Connection, pct: float, max_cap_eur: float, actor: str = "user") -> None:
    if not 0 <= pct <= 1:
        raise ValueError("pct debe estar entre 0 y 1")
    if not 0 <= max_cap_eur <= 100_000:
        raise ValueError("max_cap_eur fuera de rango")
    conn.execute(
        "INSERT INTO system_flags (key, value) VALUES ('reinvestment', %s) "
        "ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value, updated_at=now()",
        (json.dumps({"pct": pct, "max_cap_eur": max_cap_eur}),))
    write_audit(conn, actor=actor, tool="budget", action="set_reinvestment", decision="allowed",
                input_={"pct": pct, "max_cap_eur": max_cap_eur})
    emit(conn, "budget.policy_changed", actor, pct=pct, max_cap_eur=max_cap_eur)


def net_verified_revenue_30d(conn: psycopg.Connection) -> float:
    row = conn.execute(
        "SELECT COALESCE(SUM(amount_eur),0) AS s FROM ledger_entries "
        "WHERE verified AND kind IN ('revenue','fee','refund') "
        "AND ts >= now() - interval '30 days'").fetchone()
    return float(row["s"])


def effective_cap(conn: psycopg.Connection, base_cap: float | None = None) -> dict[str, Any]:
    base = settings.monthly_cap_eur if base_cap is None else base_cap
    pol = get_policy(conn)
    revenue = net_verified_revenue_30d(conn)
    bonus = max(0.0, revenue) * pol["pct"]
    cap = min(base + bonus, max(base, pol["max_cap_eur"]))
    return {"base_eur": base, "bonus_eur": round(bonus, 2), "cap_eur": round(cap, 2),
            "pct": pol["pct"], "max_cap_eur": pol["max_cap_eur"],
            "net_verified_revenue_30d_eur": round(revenue, 2),
            "capped_by_ceiling": base + bonus > cap}
