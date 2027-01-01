"""Pipeline continuo de oportunidades: estados, transiciones válidas y deduplicación."""

import hashlib
import json
import re
import unicodedata

import psycopg

from ..events import emit
from .scoring import Dim, ScoreResult, score_opportunity

TRANSITIONS = {
    "detected": {"research", "discarded"},
    "research": {"analysis", "discarded"},
    "analysis": {"validation", "research", "discarded"},
    "validation": {"approved", "analysis", "discarded"},
    "approved": {"development", "discarded"},
    "development": {"launch", "discarded"},
    "launch": {"operating", "discarded"},
    "operating": {"scaled", "discarded"},
    "scaled": {"operating", "discarded"},
    "discarded": set(),
}
STOP = {"de", "la", "el", "los", "las", "para", "con", "y", "a", "the", "of", "for", "and", "to"}


def dedupe_key(title: str) -> str:
    t = unicodedata.normalize("NFKD", title.lower()).encode("ascii", "ignore").decode()
    words = sorted({w for w in re.findall(r"[a-z0-9]+", t) if w not in STOP})
    return hashlib.sha256(" ".join(words).encode()).hexdigest()[:32]


GENERIC_WORDS = {"ai", "ia", "app", "apps", "tool", "tools", "platform", "plataforma", "para",
                 "service", "servicio", "saas", "bot", "online", "digital", "smart", "based",
                 "automated", "automatizado", "local", "first", "guide", "guia"}


def _key_words(title: str) -> set[str]:
    t = unicodedata.normalize("NFKD", title.lower()).encode("ascii", "ignore").decode()
    return {w for w in re.findall(r"[a-z0-9]+", t)
            if len(w) >= 4 and w not in STOP and w not in GENERIC_WORDS}


def similar_existing(conn: psycopg.Connection, title: str, threshold: float = 0.6) -> str | None:
    """Detecta la misma idea con otro nombre: solapamiento de palabras significativas respecto
    a la más corta de las dos (no cuenta palabras genéricas como 'AI', 'app' o 'platform')."""
    new = _key_words(title)
    if len(new) < 2:
        return None
    for r in conn.execute("SELECT title FROM opportunities ORDER BY created_at DESC LIMIT 300"
                          ).fetchall():
        old = _key_words(r["title"])
        if len(old) < 2:
            continue
        overlap = len(new & old) / min(len(new), len(old))
        if overlap >= threshold and len(new & old) >= 2:
            return r["title"]
    return None


def add_opportunity(
    conn: psycopg.Connection, title: str, summary: str = "", category: str | None = None,
    signal_ids: list[int] | None = None, owner_id: str | None = None,
) -> tuple[str, bool]:
    # Sin owner_id explícito lo fija la base de datos (usuario de la sesión o fundador).
    key = dedupe_key(title)
    row = conn.execute(
        "INSERT INTO opportunities (title, summary, category, dedupe_key, signal_ids, owner_id) "
        "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (owner_id, dedupe_key) DO NOTHING "
        "RETURNING id, owner_id",
        (title, summary, category, key, signal_ids or [], owner_id),
    ).fetchone()
    if row is None:
        existing = conn.execute(
            "SELECT id FROM opportunities WHERE dedupe_key=%s AND owner_id = COALESCE(%s::uuid, "
            "nullif(current_setting('app.owner_id', true), '')::uuid, "
            "'00000000-0000-0000-0000-000000000001'::uuid)", (key, owner_id)).fetchone()
        return str(existing["id"]), False
    oid = str(row["id"])
    emit(conn, "opportunity.detected", "intel", opportunity_id=oid, title=title)
    return oid, True


def transition(
    conn: psycopg.Connection, opp_id: str, new_status: str, *, actor: str, reason: str = ""
) -> None:
    row = conn.execute("SELECT status FROM opportunities WHERE id=%s FOR UPDATE",
                       (opp_id,)).fetchone()
    if row is None:
        raise ValueError("Oportunidad inexistente")
    if new_status not in TRANSITIONS[row["status"]]:
        raise ValueError(f"Transición no permitida: {row['status']} -> {new_status}")
    if new_status == "approved":
        cap = conn.execute("SELECT capital_required_eur AS c FROM opportunities WHERE id=%s",
                           (opp_id,)).fetchone()["c"]
        if cap > 0 and actor != "user":
            raise ValueError(
                f"Requiere capital ({cap} €): solo una persona puede aprobarla")
    if new_status == "discarded" and not reason:
        raise ValueError("Descartar exige un motivo (alimenta el aprendizaje colectivo)")
    conn.execute(
        "UPDATE opportunities SET status=%s, discard_reason=%s, updated_at=now() WHERE id=%s",
        (new_status, reason if new_status == "discarded" else None, opp_id),
    )
    emit(conn, "opportunity.transition", actor, opportunity_id=opp_id,
         frm=row["status"], to=new_status, reason=reason)
    if new_status == "approved":
        launch_business(conn, opp_id, actor=actor, reason=reason)


def launch_business(conn: psycopg.Connection, opp_id: str, *, actor: str, reason: str = "") -> str:
    """Oportunidad aprobada -> negocio en desarrollo + objetivo y tarea de plan para el CEO."""
    from .. import orchestrator
    from ..businesses import create_business

    o = conn.execute("SELECT * FROM opportunities WHERE id=%s", (opp_id,)).fetchone()
    bid = create_business(
        conn, name=o["title"][:120], actor=actor, owner_id=str(o["owner_id"]),
        opportunity_id=opp_id, description=o["summary"] or "", sector=o["category"],
        budget_eur=float(o["capital_required_eur"] or 0), status="development",
        objectives=["Primera venta real verificada", "Beneficio neto positivo"])
    gid = orchestrator.create_goal(
        conn, "ceo", f"Lanzar el negocio: {o['title'][:150]}",
        success_criteria={"first_verified_sale": True}, business_id=bid)
    orchestrator.create_task(
        conn, gid, "business.plan",
        {"business_id": bid, "opportunity_id": opp_id, "title": o["title"],
         "summary": o["summary"], "approval_note": reason},
        agent_id="ceo", key=f"business.plan|{bid}")
    return bid


def apply_scores(conn: psycopg.Connection, opp_id: str, dims: dict[str, Dim]) -> ScoreResult:
    from ..strategy import get_strategy

    res = score_opportunity(dims, get_strategy(conn).get("weights"))
    for name, d in dims.items():
        conn.execute(
            "INSERT INTO opportunity_scores (opportunity_id, dimension, value, confidence,"
            " evidence) VALUES (%s,%s,%s,%s,%s) ON CONFLICT (opportunity_id, dimension) "
            "DO UPDATE SET value=EXCLUDED.value, confidence=EXCLUDED.confidence,"
            " evidence=EXCLUDED.evidence, updated_at=now()",
            (opp_id, name, d.value, d.confidence, json.dumps(d.evidence)),
        )
    conn.execute(
        "UPDATE opportunities SET score=%s, confidence=%s, rank_value=%s, updated_at=now() "
        "WHERE id=%s", (res.score, res.confidence, res.rank_value, opp_id))
    if res.rejected:
        row = conn.execute("SELECT status FROM opportunities WHERE id=%s", (opp_id,)).fetchone()
        if row["status"] != "discarded":
            transition(conn, opp_id, "discarded", actor="scoring", reason=res.rejected)
    return res


def top_opportunities(conn: psycopg.Connection, limit: int = 10) -> list[dict]:
    return conn.execute(
        "SELECT * FROM opportunities WHERE status NOT IN ('discarded') AND rank_value IS NOT NULL"
        " ORDER BY rank_value DESC LIMIT %s", (limit,)).fetchall()
