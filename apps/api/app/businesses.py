"""Espacios de negocio: cada negocio tiene estado, objetivos, presupuesto virtual, productos,
canales, historial de decisiones y su propia cuenta de resultados.

Cuenta de resultados: solo ingresos VERIFICADOS; costes = comisiones, reembolsos y modelos de IA
imputados (llamadas de tareas de objetivos del negocio). La actividad nunca cuenta como éxito.
"""

import json
from typing import Any

import psycopg

from .audit import write_audit
from .events import emit

STATUSES = ["research", "validation", "development", "ready_to_launch", "operating",
            "optimizing", "scaling", "paused", "closed"]
TRANSITIONS: dict[str, set[str]] = {
    "research": {"validation", "closed", "paused"},
    "validation": {"development", "research", "closed", "paused"},
    "development": {"ready_to_launch", "closed", "paused"},
    "ready_to_launch": {"operating", "development", "closed", "paused"},
    "operating": {"optimizing", "scaling", "paused", "closed"},
    "optimizing": {"operating", "scaling", "paused", "closed"},
    "scaling": {"operating", "optimizing", "paused", "closed"},
    "paused": {"research", "validation", "development", "operating", "closed"},
    "closed": set(),
}
# Pasos que implican exponer el negocio o dinero: solo una persona.
HUMAN_ONLY = {"operating", "scaling"}


def record_decision(conn: psycopg.Connection, *, actor: str, decision: str, rationale: str,
                    business_id: str | None = None, opportunity_id: str | None = None,
                    evidence: dict | None = None, owner_id: str | None = None) -> None:
    if len(rationale.strip()) < 5:
        raise ValueError("Toda decisión necesita un motivo")
    conn.execute(
        "INSERT INTO decisions (owner_id, business_id, opportunity_id, actor, decision, rationale,"
        " evidence) VALUES (%s,%s,%s,%s,%s,%s,%s)",
        (owner_id, business_id, opportunity_id, actor, decision, rationale[:2000],
         json.dumps(evidence or {}, default=str)))


def create_business(
    conn: psycopg.Connection, *, name: str, actor: str, owner_id: str | None = None,
    opportunity_id: str | None = None, description: str = "", business_model: str | None = None,
    sector: str | None = None, budget_eur: float = 0, status: str = "research",
    objectives: list[str] | None = None,
) -> str:
    if status not in STATUSES:
        raise ValueError(f"Estado inválido: {status}")
    if len(name.strip()) < 3:
        raise ValueError("Nombre demasiado corto")
    row = conn.execute(
        "INSERT INTO businesses (owner_id, opportunity_id, name, description, business_model,"
        " sector, status, budget_eur, objectives) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) "
        "ON CONFLICT (owner_id, opportunity_id) DO NOTHING RETURNING id, owner_id",
        (owner_id, opportunity_id, name.strip()[:120], description[:4000], business_model,
         sector, status, budget_eur, json.dumps(objectives or []))).fetchone()
    if row is None:
        existing = conn.execute("SELECT id FROM businesses WHERE opportunity_id=%s",
                                (opportunity_id,)).fetchone()
        return str(existing["id"])
    bid = str(row["id"])
    if opportunity_id:  # los productos de la oportunidad pasan al negocio
        conn.execute("UPDATE products SET business_id=%s WHERE opportunity_id=%s AND owner_id=%s",
                     (bid, opportunity_id, row["owner_id"]))
    record_decision(conn, actor=actor, decision="create_business", business_id=bid,
                    opportunity_id=opportunity_id,
                    rationale=f"Negocio creado en estado '{status}'")
    emit(conn, "business.created", actor, business_id=bid, name=name)
    return bid


def transition(conn: psycopg.Connection, business_id: str, new_status: str, *, actor: str,
               reason: str, owner_id: str | None = None) -> None:
    """owner_id opcional: con conexión de usuario RLS ya filtra; con la del sistema, limita."""
    row = conn.execute("SELECT status FROM businesses WHERE id=%s AND (%s::uuid IS NULL OR "
                       "owner_id=%s::uuid) FOR UPDATE", (business_id, owner_id, owner_id)).fetchone()
    if row is None:
        raise ValueError("Negocio inexistente")
    if new_status not in TRANSITIONS[row["status"]]:
        raise ValueError(f"Transición no permitida: {row['status']} -> {new_status}")
    if new_status in HUMAN_ONLY and actor != "user":
        raise ValueError(f"Pasar a '{new_status}' lo decide una persona")
    conn.execute("UPDATE businesses SET status=%s, updated_at=now(), closed_reason=%s WHERE id=%s",
                 (new_status, reason if new_status == "closed" else None, business_id))
    record_decision(conn, actor=actor, decision=f"status:{row['status']}->{new_status}",
                    rationale=reason, business_id=business_id)
    write_audit(conn, actor=actor, tool="business", action="transition", decision="allowed",
                input_={"business_id": business_id, "to": new_status})
    emit(conn, "business.transition", actor, business_id=business_id, frm=row["status"],
         to=new_status)


def pnl(conn: psycopg.Connection, business_id: str) -> dict[str, float]:
    led = conn.execute(
        "SELECT COALESCE(SUM(amount_eur) FILTER (WHERE kind='revenue' AND verified),0) AS revenue,"
        " COALESCE(SUM(amount_eur) FILTER (WHERE kind='fee'),0) AS fees,"
        " COALESCE(SUM(amount_eur) FILTER (WHERE kind='refund'),0) AS refunds,"
        " COALESCE(SUM(amount_eur) FILTER (WHERE kind='cost_tool'),0) AS tools "
        "FROM ledger_entries WHERE business_id=%s", (business_id,)).fetchone()
    ai = conn.execute(
        "SELECT COALESCE(SUM(l.cost_eur),0) AS ai FROM llm_calls l JOIN tasks t ON t.id=l.task_id "
        "JOIN goals g ON g.id=t.goal_id WHERE g.business_id=%s", (business_id,)).fetchone()["ai"]
    revenue = float(led["revenue"])
    costs = -float(led["fees"]) - float(led["refunds"]) - float(led["tools"]) + float(ai)
    return {"revenue_eur": round(revenue, 2), "fees_eur": round(-float(led["fees"]), 2),
            "refunds_eur": round(-float(led["refunds"]), 2), "ai_cost_eur": round(float(ai), 4),
            "tool_cost_eur": round(-float(led["tools"]), 2), "costs_eur": round(costs, 2),
            "profit_eur": round(revenue - costs, 2)}


def portfolio(conn: psycopg.Connection, owner_id: str | None = None) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT id::text AS id, name, status, sector, business_model, budget_eur, created_at, "
        "updated_at FROM businesses WHERE (%s::uuid IS NULL OR owner_id=%s::uuid) "
        "ORDER BY (status='closed'), updated_at DESC", (owner_id, owner_id)).fetchall()
    for r in rows:
        r.update(pnl(conn, r["id"]))
    return rows
