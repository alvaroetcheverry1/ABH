"""Collective Intelligence: convierte resultados de todos los negocios en aprendizajes reutilizables.

Solo se guardan patrones agregados (categoría, motivo, recuento). Nunca datos de clientes ni
credenciales. Los aprendizajes se ofrecen a los agentes de descubrimiento y evaluación.
"""

import json
import re
from collections import defaultdict

import psycopg

MIN_SUPPORT = 3  # veces que debe repetirse un motivo para considerarlo patrón


def _normalize(reason: str) -> str:
    r = re.sub(r"\d+([.,]\d+)?", "N", reason.lower())
    return re.sub(r"\s+", " ", r).strip()[:120]


def extract_patterns(conn: psycopg.Connection) -> int:
    """Agrupa descartes y fallos por categoría y motivo; registra los que se repiten."""
    groups: dict[tuple[str, str], list[str]] = defaultdict(list)
    for r in conn.execute(
        "SELECT COALESCE(category,'general') AS cat, discard_reason AS why, id::text AS oid "
        "FROM opportunities WHERE status='discarded' AND discard_reason IS NOT NULL"
    ).fetchall():
        groups[(r["cat"], _normalize(r["why"]))].append(r["oid"])
    for r in conn.execute(
        "SELECT COALESCE(category,'general') AS cat, statement AS why, opportunity_id::text AS oid "
        "FROM learnings WHERE kind='failure'").fetchall():
        key = (r["cat"], _normalize(r["why"].split(":", 1)[-1]))
        groups[key].append(r["oid"] or "-")
    created = 0
    for (cat, why), oids in groups.items():
        if len(oids) < MIN_SUPPORT:
            continue
        stmt = f"En '{cat}', {len(oids)} oportunidades fallaron o se descartaron por: {why}"
        exists = conn.execute(
            "SELECT id FROM learnings WHERE kind='pattern' AND category=%s AND "
            "evidence->>'reason'=%s", (cat, why)).fetchone()
        ev = json.dumps({"reason": why, "count": len(oids)})
        if exists:
            conn.execute("UPDATE learnings SET supporting_count=%s, statement=%s, evidence=%s "
                         "WHERE id=%s", (len(oids), stmt, ev, exists["id"]))
        else:
            conn.execute(
                "INSERT INTO learnings (kind, category, statement, evidence, supporting_count) "
                "VALUES ('pattern',%s,%s,%s,%s)", (cat, stmt, ev, len(oids)))
            created += 1
    return created


def learnings_for(conn: psycopg.Connection, category: str | None = None, limit: int = 15
                  ) -> list[dict]:
    return conn.execute(
        "SELECT kind, category, statement, supporting_count FROM learnings "
        "WHERE (%s::text IS NULL OR category = %s OR category IS NULL OR kind='pattern') "
        "ORDER BY (kind='pattern') DESC, supporting_count DESC, created_at DESC LIMIT %s",
        (category, category, limit)).fetchall()
