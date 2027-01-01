"""Motor de políticas: decide si una llamada a herramienta se permite, requiere aprobación
o se deniega. Se evalúa SIEMPRE antes de ejecutar la herramienta.

Niveles: autonomous (se ejecuta), conditional y restricted (requieren aprobación humana).
"""

import hashlib
import json
from dataclasses import dataclass
from typing import Any

import psycopg

from .audit import write_audit
from .control import agent_enabled, is_paused
from .events import emit

# Efecto declarado en el manifiesto de la herramienta -> (decisión, nivel)
EFFECT_DEFAULTS = {
    "lectura": ("allow", "autonomous"),
    "escritura_local": ("allow", "autonomous"),
    "escritura_externa": ("require_approval", "conditional"),
    "financiero": ("require_approval", "restricted"),
}


@dataclass
class Decision:
    decision: str  # allowed | denied | needs_approval
    tier: str
    reason: str
    rule_id: str | None = None
    approval_id: str | None = None


def fingerprint(tool_id: str, action: str, params: dict[str, Any] | None) -> str:
    canon = json.dumps({"t": tool_id, "a": action, "p": params or {}}, sort_keys=True,
                       default=str, separators=(",", ":"))
    return hashlib.sha256(canon.encode()).hexdigest()


def _consume_approval(conn: psycopg.Connection, fp: str, task_id: str | None) -> str | None:
    """Usa una aprobación humana previa y exacta (misma herramienta, acción y parámetros).
    Cada aprobación sirve una sola vez, para que reanudar una tarea no la reabra en bucle."""
    row = conn.execute(
        "UPDATE approvals SET consumed_at=now() WHERE id = ("
        " SELECT id FROM approvals WHERE fingerprint=%s AND status='approved'"
        " AND consumed_at IS NULL AND (task_id IS NOT DISTINCT FROM %s::uuid)"
        " ORDER BY decided_at LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING id",
        (fp, task_id)).fetchone()
    return str(row["id"]) if row else None


def _matches(match: dict[str, Any], ctx: dict[str, Any]) -> bool:
    return all(ctx.get(k) == v for k, v in match.items())


def evaluate(
    conn: psycopg.Connection, *, agent_id: str, tool_id: str, action: str, effect: str
) -> Decision:
    if is_paused(conn):
        return Decision("denied", "restricted", "sistema en pausa")
    if not agent_enabled(conn, agent_id):
        return Decision("denied", "restricted", "agente desactivado")
    granted = conn.execute(
        "SELECT 1 FROM tool_grants WHERE agent_id=%s AND tool_id=%s", (agent_id, tool_id)
    ).fetchone()
    if not granted:
        return Decision("denied", "restricted", "herramienta no concedida a este agente")

    ctx = {"agent_id": agent_id, "tool_id": tool_id, "action": action, "effect": effect}
    for rule in conn.execute(
        "SELECT * FROM policy_rules WHERE enabled ORDER BY priority"
    ).fetchall():
        if _matches(rule["match"], ctx):
            mapping = {"allow": "allowed", "require_approval": "needs_approval", "deny": "denied"}
            return Decision(mapping[rule["effect"]], rule["tier"], "regla explícita",
                            str(rule["id"]))

    if effect not in EFFECT_DEFAULTS:
        return Decision("denied", "restricted", f"efecto desconocido: {effect}")
    eff, tier = EFFECT_DEFAULTS[effect]
    return Decision("allowed" if eff == "allow" else "needs_approval", tier,
                    f"política por defecto para '{effect}'")


def guard(
    conn: psycopg.Connection,
    *,
    agent_id: str,
    tool_id: str,
    action: str,
    effect: str,
    params: dict[str, Any] | None = None,
    task_id: str | None = None,
    rationale: str = "",
) -> Decision:
    """Evalúa, audita y, si hace falta, abre una solicitud de aprobación."""
    d = evaluate(conn, agent_id=agent_id, tool_id=tool_id, action=action, effect=effect)
    fp = fingerprint(tool_id, action, params)
    if d.decision == "needs_approval":
        used = _consume_approval(conn, fp, task_id)
        if used:
            d = Decision("allowed", d.tier, "aprobación humana previa", d.rule_id, used)
        else:
            d.approval_id = request_approval(
                conn, task_id=task_id, requested_by=agent_id, rationale=rationale or d.reason,
                action={"tool": tool_id, "action": action, "effect": effect, "tier": d.tier,
                        "params": params or {}}, fingerprint=fp,
            )
    write_audit(conn, actor=agent_id, tool=tool_id, action=action, decision=d.decision,
                rule_id=d.rule_id, input_=params, output={"reason": d.reason, "tier": d.tier})
    emit(conn, f"policy.{d.decision}", agent_id, task_id=task_id, tool=tool_id, action=action,
         tier=d.tier)
    return d


def request_approval(
    conn: psycopg.Connection, *, task_id: str | None, requested_by: str,
    action: dict[str, Any], rationale: str, fingerprint: str | None = None,
) -> str:
    from .audit import redact

    row = conn.execute(
        "INSERT INTO approvals (task_id, requested_by, action, rationale, fingerprint) "
        "VALUES (%s,%s,%s,%s,%s) RETURNING id",
        (task_id, requested_by, json.dumps(redact(action), default=str), rationale, fingerprint),
    ).fetchone()
    if task_id:
        conn.execute(
            "UPDATE tasks SET status='awaiting_approval', updated_at=now() "
            "WHERE id=%s AND status='running'", (task_id,),
        )
    return str(row["id"])


def decide_approval(
    conn: psycopg.Connection, approval_id: str, approve: bool, note: str = ""
) -> None:
    row = conn.execute(
        "UPDATE approvals SET status=%s, decided_at=now(), decided_note=%s "
        "WHERE id=%s AND status='pending' RETURNING task_id",
        ("approved" if approve else "rejected", note, approval_id),
    ).fetchone()
    if row is None:
        raise ValueError("Aprobación inexistente o ya resuelta")
    if row["task_id"]:
        conn.execute(
            "UPDATE tasks SET status=%s, updated_at=now() "
            "WHERE id=%s AND status='awaiting_approval'",
            ("ready" if approve else "cancelled", row["task_id"]),
        )
    write_audit(conn, actor="user", tool="approvals", action="decide",
                decision="allowed" if approve else "denied",
                input_={"approval_id": approval_id, "note": note})
    emit(conn, "approval.approved" if approve else "approval.rejected", "user",
         approval_id=approval_id)
