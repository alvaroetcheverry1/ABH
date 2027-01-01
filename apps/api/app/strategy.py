"""Directrices estratégicas del usuario: texto que leen los agentes y pesos del scoring.

Se guardan en system_flags['strategy'] y se cambian sin tocar código (API / dashboard).
"""

import json
from typing import Any

import psycopg

from .audit import write_audit
from .events import emit
from .intel.scoring import DEFAULT_WEIGHTS

PROFIT_STRATEGY: dict[str, Any] = {
    "name": "maximizar beneficio",
    "directives": [
        ("Objetivo: maximizar el beneficio neto real (ingresos verific"
         "ados menos costes), no el número de negocios ni la actividad."),
        ("Cualquier sector y cualquier tipo de cliente."),
        ("Prioriza clientes con capacidad y costumbre de pagar (empresas, profesion"
         "ales) y precios altos o recurrentes (suscripciones, servicios continuos)."),
        ("Se permiten negocios con inversión si el retorno esper"
         "ado lo justifica; indica siempre el capital necesario."),
        ("Prioriza márgenes altos y negocios que escalen sin aumentar costes en proporción."),
        ("Prefiere ideas que puedan validarse con ventas reales en pocas semanas."),
        ("Nada ilegal ni que dependa de incumplir las condiciones de otras plataformas."),
    ],
    "weights": {
        "demand": 14, "demand_trend": 6, "competition": 8, "saturation": 5, "entry_cost": 6,
        "operating_cost": 6, "margin": 16, "time_to_first_sale": 8, "automation": 9,
        "scalability": 12, "legal_risk": 5, "third_party_dependency": 3, "evidence_reliability": 2,
    },
}


def get_strategy(conn: psycopg.Connection) -> dict[str, Any]:
    row = conn.execute("SELECT value FROM system_flags WHERE key='strategy'").fetchone()
    if not row:
        return {"name": "por defecto", "directives": [], "weights": dict(DEFAULT_WEIGHTS)}
    return row["value"]


def set_strategy(conn: psycopg.Connection, strategy: dict[str, Any], actor: str = "user") -> None:
    weights = strategy.get("weights") or {}
    unknown = set(weights) - set(DEFAULT_WEIGHTS)
    if unknown:
        raise ValueError(f"Dimensiones desconocidas: {sorted(unknown)}")
    if any(not 0 <= float(w) <= 100 for w in weights.values()) or sum(weights.values()) <= 0:
        raise ValueError("Pesos fuera de rango")
    directives = [str(d)[:400] for d in strategy.get("directives", [])][:20]
    value = {"name": str(strategy.get("name", "personalizada"))[:80], "directives": directives,
             "weights": {**DEFAULT_WEIGHTS, **{k: float(v) for k, v in weights.items()}}}
    conn.execute("INSERT INTO system_flags (key, value) VALUES ('strategy', %s) ON CONFLICT (key) "
                 "DO UPDATE SET value=EXCLUDED.value, updated_at=now()", (json.dumps(value),))
    write_audit(conn, actor=actor, tool="strategy", action="set", decision="allowed",
                input_={"name": value["name"]})
    emit(conn, "strategy.changed", actor, name=value["name"])


def directives_text(conn: psycopg.Connection) -> str:
    st = get_strategy(conn)
    if not st.get("directives"):
        return ""
    lines = "\n".join(f"- {d}" for d in st["directives"])
    return f"\n\nDirectrices estratégicas del usuario (obligatorias):\n{lines}\n"
