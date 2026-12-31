from pathlib import Path
from typing import Any

import psycopg
import yaml

from ..config import ROOT
from ..tools.registry import BUILTIN

AGENTS_DIR = ROOT / "packages" / "agents"


def load_manifests(directory: Path = AGENTS_DIR) -> dict[str, dict[str, Any]]:
    return {m["id"]: m for m in (yaml.safe_load(p.read_text()) for p in sorted(directory.glob("*.yaml")))}


def sync_to_db(conn: psycopg.Connection, manifests: dict[str, dict[str, Any]]) -> None:
    """Registra agentes, herramientas y permisos. Crea versión nueva solo si el manifiesto cambió."""
    import json

    for tool in BUILTIN.values():
        conn.execute("INSERT INTO tools (id, kind) VALUES (%s,'builtin') ON CONFLICT DO NOTHING",
                     (tool.id,))
        conn.execute(
            "INSERT INTO tool_versions (tool_id, version, manifest, trust_level, created_by) "
            "VALUES (%s,1,%s,3,'system') ON CONFLICT DO NOTHING",
            (tool.id, json.dumps({"effect": tool.effect, "description": tool.description})),
        )
    for aid, m in manifests.items():
        conn.execute(
            "INSERT INTO agents (id, department) VALUES (%s,%s) ON CONFLICT DO NOTHING",
            (aid, m["department"]),
        )
        cur = conn.execute(
            "SELECT version, manifest FROM agent_versions WHERE agent_id=%s "
            "ORDER BY version DESC LIMIT 1", (aid,)
        ).fetchone()
        if cur is None or cur["manifest"] != m:
            v = (cur["version"] + 1) if cur else 1
            conn.execute(
                "INSERT INTO agent_versions (agent_id, version, manifest) VALUES (%s,%s,%s)",
                (aid, v, json.dumps(m)),
            )
            conn.execute("UPDATE agents SET current_version=%s WHERE id=%s", (v, aid))
        conn.execute("DELETE FROM tool_grants WHERE agent_id=%s", (aid,))
        for t in m.get("herramientas", []):
            if t not in BUILTIN:
                raise ValueError(f"{aid}: herramienta desconocida {t}")
            conn.execute("INSERT INTO tool_grants (agent_id, tool_id) VALUES (%s,%s)", (aid, t))
        cap = m.get("limites", {}).get("eur_dia")
        if cap is not None:
            conn.execute(
                "INSERT INTO budgets (scope, scope_id, period, cap_eur) VALUES ('agent',%s,'day',%s)"
                " ON CONFLICT (scope, scope_id, period) DO UPDATE SET cap_eur=EXCLUDED.cap_eur",
                (aid, cap),
            )
