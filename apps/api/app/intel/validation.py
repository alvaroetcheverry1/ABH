"""Business Validation Engine. Principio: interés y registros NO son ventas.

Una oportunidad solo se valida con compras reales verificadas dentro del coste de captación
permitido. Los resultados negativos generan aprendizajes que alimentan evaluaciones futuras.
"""

import json
from typing import Any

import psycopg

from ..events import emit

DEFAULT_CRITERIA = {
    "min_visits": 200,       # muestra mínima para concluir algo
    "min_signups": 20,       # interés (no basta)
    "min_paid_orders": 3,    # ventas reales verificadas
    "max_cac_eur": 15.0,     # coste de captación máximo por compra
}


def create_experiment(
    conn: psycopg.Connection, opportunity_id: str, hypothesis: str,
    criteria: dict[str, float] | None = None, kind: str = "landing_test",
) -> str:
    crit = {**DEFAULT_CRITERIA, **(criteria or {})}
    row = conn.execute(
        "INSERT INTO experiments (opportunity_id, kind, hypothesis, criteria) "
        "VALUES (%s,%s,%s,%s) RETURNING id",
        (opportunity_id, kind, hypothesis, json.dumps(crit))).fetchone()
    emit(conn, "experiment.created", "validation", experiment_id=str(row["id"]))
    return str(row["id"])


def record_metric(
    conn: psycopg.Connection, experiment_id: str, metric: str, value: float,
    verified: bool = False,
) -> None:
    conn.execute(
        "INSERT INTO experiment_metrics (experiment_id, metric, value, verified) "
        "VALUES (%s,%s,%s,%s)", (experiment_id, metric, value, verified))


def _totals(conn: psycopg.Connection, experiment_id: str) -> dict[str, float]:
    rows = conn.execute(
        "SELECT metric, sum(value) AS v FROM experiment_metrics WHERE experiment_id=%s "
        "AND (verified OR metric IN ('visits','signups','checkout_starts')) GROUP BY metric",
        (experiment_id,)).fetchall()
    return {r["metric"]: float(r["v"]) for r in rows}


def evaluate(conn: psycopg.Connection, experiment_id: str) -> dict[str, Any]:
    """Calcula el veredicto. Las compras e ingresos cuentan solo si están verificados."""
    exp = conn.execute("SELECT * FROM experiments WHERE id=%s", (experiment_id,)).fetchone()
    if exp is None:
        raise ValueError("Experimento inexistente")
    c = exp["criteria"]
    t = _totals(conn, experiment_id)
    visits, signups = t.get("visits", 0), t.get("signups", 0)
    orders = t.get("paid_orders", 0)
    spend = float(exp["spend_eur"])
    cac = (spend / orders) if orders else None

    if visits < c["min_visits"]:
        verdict, why = "inconclusive", f"muestra insuficiente ({visits:.0f}/{c['min_visits']} visitas)"
    elif orders >= c["min_paid_orders"] and (cac is None or cac <= c["max_cac_eur"]):
        verdict, why = "validated", f"{orders:.0f} compras verificadas, CAC {cac or 0:.2f} €"
    elif orders >= c["min_paid_orders"]:
        verdict, why = "failed", f"hay ventas pero el CAC ({cac:.2f} €) supera {c['max_cac_eur']} €"
    elif signups >= c["min_signups"]:
        verdict, why = "interest_only", "hay interés pero no compras: no se valida"
    else:
        verdict, why = "failed", "ni interés ni compras suficientes"

    conn.execute("UPDATE experiments SET status=%s, ended_at=CASE WHEN %s='inconclusive' "
                 "THEN NULL ELSE now() END WHERE id=%s", (verdict, verdict, experiment_id))
    result = {"verdict": verdict, "reason": why, "totals": t, "cac_eur": cac}
    if verdict in ("failed", "interest_only"):
        opp = conn.execute("SELECT category, title FROM opportunities WHERE id=%s",
                           (exp["opportunity_id"],)).fetchone()
        conn.execute(
            "INSERT INTO learnings (kind, category, statement, evidence, opportunity_id) "
            "VALUES ('failure',%s,%s,%s,%s)",
            (opp["category"], f"{opp['title']}: {why}", json.dumps(result),
             exp["opportunity_id"]))
    emit(conn, f"experiment.{verdict}", "validation", experiment_id=experiment_id, reason=why)
    return result
