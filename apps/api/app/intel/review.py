"""Revisión cruzada: un segundo modelo puntúa la oportunidad sin ver las cifras del primero.

Si ambos discrepan mucho en alguna dimensión, la oportunidad queda 'disputed' y su confianza
baja. Un veredicto 'discard' del revisor no descarta por sí solo: pasa al CEO con el motivo.
"""

import json
from typing import Any

import psycopg

from ..events import emit
from .scoring import CONFIDENCE_FACTOR, DEFAULT_WEIGHTS

DISPUTE_DELTA = 25  # puntos de diferencia en una dimensión con peso relevante
MIN_WEIGHT = 6


def save_review(
    conn: psycopg.Connection, opp_id: str, reviewer: str, model: str | None,
    dims: dict[str, dict[str, Any]], verdict: str, rationale: str,
) -> dict[str, Any]:
    if verdict not in ("pursue", "watch", "discard"):
        raise ValueError("verdict debe ser pursue, watch o discard")
    if len(rationale.strip()) < 20:
        raise ValueError("rationale demasiado corta: explica el motivo")
    clean: dict[str, dict[str, Any]] = {}
    for name, d in dims.items():
        if name not in DEFAULT_WEIGHTS:
            raise ValueError(f"dimensión desconocida: {name}")
        if not 0 <= float(d["value"]) <= 100 or d.get("confidence") not in CONFIDENCE_FACTOR:
            raise ValueError(f"{name}: valor o confianza inválidos")
        clean[name] = {"value": float(d["value"]), "confidence": d["confidence"]}
    if conn.execute("SELECT 1 FROM opportunities WHERE id=%s", (opp_id,)).fetchone() is None:
        raise ValueError("oportunidad inexistente")
    conn.execute(
        "INSERT INTO opportunity_reviews (opportunity_id, reviewer, model, dims, verdict, rationale)"
        " VALUES (%s,%s,%s,%s,%s,%s)",
        (opp_id, reviewer, model, json.dumps(clean), verdict, rationale[:2000]))
    return evaluate_consensus(conn, opp_id)


def evaluate_consensus(conn: psycopg.Connection, opp_id: str) -> dict[str, Any]:
    original = {r["dimension"]: float(r["value"]) for r in conn.execute(
        "SELECT dimension, value FROM opportunity_scores WHERE opportunity_id=%s",
        (opp_id,)).fetchall()}
    rv = conn.execute("SELECT dims, verdict FROM opportunity_reviews WHERE opportunity_id=%s "
                      "ORDER BY id DESC LIMIT 1", (opp_id,)).fetchone()
    if rv is None:
        return {"review_status": "unreviewed"}
    disputes = []
    for dim, d in rv["dims"].items():
        if dim in original and DEFAULT_WEIGHTS.get(dim, 0) >= MIN_WEIGHT:
            delta = abs(original[dim] - d["value"])
            if delta >= DISPUTE_DELTA:
                disputes.append({"dimension": dim, "original": original[dim],
                                 "review": d["value"], "delta": delta})
    status = "disputed" if disputes or rv["verdict"] == "discard" else "agreed"
    conn.execute("UPDATE opportunities SET review_status=%s, review_verdict=%s, updated_at=now() "
                 "WHERE id=%s", (status, rv["verdict"], opp_id))
    if status == "disputed":
        # la discrepancia resta confianza: dos modelos que no coinciden no aportan certeza
        conn.execute("UPDATE opportunities SET confidence = confidence * 0.7, "
                     "rank_value = score * confidence * 0.7 WHERE id=%s AND confidence IS NOT NULL",
                     (opp_id,))
    emit(conn, f"opportunity.review_{status}", "review", opportunity_id=opp_id,
         verdict=rv["verdict"], disputes=len(disputes))
    return {"review_status": status, "verdict": rv["verdict"], "disputes": disputes}


def pending_reviews(conn: psycopg.Connection, limit: int = 3) -> list[str]:
    rows = conn.execute(
        "SELECT id::text AS id FROM opportunities WHERE status='detected' AND score IS NOT NULL "
        "AND review_status='unreviewed' AND NOT EXISTS ("
        " SELECT 1 FROM tasks t WHERE t.type='review.run' AND t.input->>'opportunity_id'="
        " opportunities.id::text) ORDER BY rank_value DESC NULLS LAST LIMIT %s", (limit,)).fetchall()
    return [r["id"] for r in rows]
