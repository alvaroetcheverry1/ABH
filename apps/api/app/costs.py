"""Cost Intelligence: gasto real, proyección a fin de mes y alertas de presupuesto."""

from typing import Any

import psycopg

from .events import emit


def summary(conn: psycopg.Connection, cap_eur: float | None = None) -> dict[str, Any]:
    from .budget import effective_cap

    policy = effective_cap(conn)
    cap = policy["cap_eur"] if cap_eur is None else cap_eur
    row = conn.execute(
        "SELECT COALESCE(SUM(cost_eur),0) AS spent, COUNT(*) AS calls, "
        "EXTRACT(day FROM now()) AS day, "
        "EXTRACT(day FROM (date_trunc('month', now()) + interval '1 month - 1 day')) AS days "
        "FROM llm_calls WHERE ts >= date_trunc('month', now())").fetchone()
    spent, day, days = float(row["spent"]), float(row["day"]), float(row["days"])
    projected = spent / day * days if day else 0.0
    daily = conn.execute(
        "SELECT ts::date AS day, SUM(cost_eur) AS eur, COUNT(*) AS calls FROM llm_calls "
        "WHERE ts >= now() - interval '30 days' GROUP BY 1 ORDER BY 1").fetchall()
    by_goal = conn.execute(
        "SELECT g.id, left(g.statement, 70) AS goal, SUM(l.cost_eur) AS eur, COUNT(*) AS calls "
        "FROM llm_calls l JOIN tasks t ON t.id=l.task_id JOIN goals g ON g.id=t.goal_id "
        "WHERE l.ts >= date_trunc('month', now()) GROUP BY g.id, g.statement "
        "ORDER BY eur DESC LIMIT 10").fetchall()
    return {
        "spent_eur": round(spent, 4), "cap_eur": cap, "pct": round(spent / cap * 100, 1) if cap else 0,
        "projected_eur": round(projected, 2), "will_exceed": projected > cap,
        "calls": row["calls"], "daily": daily, "by_goal": by_goal, "budget": policy,
    }


def check_alerts(conn: psycopg.Connection, cap_eur: float | None = None) -> list[str]:
    """Emite una alerta por umbral (80 % y 100 %) y por mes, sin repetirla."""
    s = summary(conn, cap_eur)
    fired: list[str] = []
    for label, threshold in (("warning_80", 80), ("exceeded_100", 100)):
        if s["pct"] < threshold:
            continue
        kind = f"budget.{label}"
        seen = conn.execute(
            "SELECT 1 FROM events WHERE kind=%s AND ts >= date_trunc('month', now())", (kind,)
        ).fetchone()
        if not seen:
            emit(conn, kind, "cost-intelligence", spent=s["spent_eur"], cap=s["cap_eur"])
            fired.append(kind)
    return fired
