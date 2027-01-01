"""Registro de auditoría con cadena de hashes y redacción de secretos."""

import hashlib
import json
from typing import Any

import psycopg

SENSITIVE = ("key", "token", "secret", "password", "authorization", "credential", "cookie")
MAX_STR = 2000


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: "[REDACTED]" if any(s in str(k).lower() for s in SENSITIVE) else redact(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact(v) for v in value]
    if isinstance(value, str) and len(value) > MAX_STR:
        return value[:MAX_STR] + "…[truncado]"
    return value


def _digest(prev: str | None, fields: dict[str, Any]) -> str:
    body = json.dumps(fields, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(f"{prev or ''}|{body}".encode()).hexdigest()


def write_audit(
    conn: psycopg.Connection,
    *,
    actor: str,
    tool: str,
    action: str,
    decision: str,
    rule_id: str | None = None,
    input_: Any = None,
    output: Any = None,
) -> None:
    conn.execute("SELECT pg_advisory_xact_lock(7001)")  # serializa la cadena
    # Función SECURITY DEFINER: la cadena continúa aunque RLS oculte la tabla al usuario
    prev = conn.execute("SELECT audit_last_hash() AS h").fetchone()["h"]
    fields = {
        "actor": actor, "tool": tool, "action": action, "decision": decision,
        "rule_id": rule_id, "input": redact(input_), "output": redact(output),
    }
    # Sin RETURNING: un usuario puede escribir en la auditoría pero no leerla (RLS).
    conn.execute(
        "INSERT INTO audit_log (actor, tool, action, decision, rule_id, input_redacted,"
        " output_redacted, prev_hash, hash) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (actor, tool, action, decision, rule_id,
         json.dumps(fields["input"], default=str), json.dumps(fields["output"], default=str),
         prev, _digest(prev, fields)),
    )


def verify_chain(conn: psycopg.Connection) -> bool:
    prev = None
    for r in conn.execute("SELECT * FROM audit_log ORDER BY id").fetchall():
        fields = {
            "actor": r["actor"], "tool": r["tool"], "action": r["action"],
            "decision": r["decision"],
            "rule_id": str(r["rule_id"]) if r["rule_id"] else None,
            "input": r["input_redacted"], "output": r["output_redacted"],
        }
        if r["prev_hash"] != prev or r["hash"] != _digest(prev, fields):
            return False
        prev = r["hash"]
    return True
