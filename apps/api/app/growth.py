"""Estrategia de distribución: qué canales usar para vender cada producto o servicio."""

import json
from functools import lru_cache
from typing import Any

import psycopg
import yaml

from .config import ROOT
from .events import emit

CATALOG = ROOT / "packages" / "channels.yaml"
PRIORITIES = ("alta", "media", "baja")


@lru_cache(maxsize=1)
def catalog() -> dict[str, dict[str, Any]]:
    return {c["id"]: c for c in yaml.safe_load(CATALOG.read_text())["channels"]}


def validate_plan(plan: dict[str, Any]) -> dict[str, Any]:
    chans = plan.get("channels")
    if not isinstance(chans, list) or not 1 <= len(chans) <= 8:
        raise ValueError("El plan necesita entre 1 y 8 canales")
    cat = catalog()
    clean = []
    for c in chans:
        cid = str(c.get("id", "")).strip()
        if not cid:
            raise ValueError("Cada canal necesita id (del catálogo o uno nuevo)")
        pr = c.get("priority")
        if pr not in PRIORITIES:
            raise ValueError("priority debe ser alta, media o baja")
        for f in ("why", "first_action", "success_metric"):
            if len(str(c.get(f, "")).strip()) < 10:
                raise ValueError(f"{cid}: falta {f} concreto")
        known = cat.get(cid)
        clean.append({
            "id": cid, "name": known["name"] if known else str(c.get("name", cid))[:80],
            "priority": pr, "why": str(c["why"])[:600], "first_action": str(c["first_action"])[:400],
            "success_metric": str(c["success_metric"])[:200],
            "cost": str(c.get("cost") or (known or {}).get("cost", ""))[:120],
            "risks": str(c.get("risks", ""))[:400],
            "automation": known["automation"] if known else "unknown",
            "in_catalog": bool(known),  # fuera del catálogo = sin verificar
            "needs": known.get("needs", []) if known else list(c.get("needs", []))[:5],
        })
    order = {p: i for i, p in enumerate(PRIORITIES)}
    clean.sort(key=lambda x: order[x["priority"]])
    summary = str(plan.get("summary", "")).strip()
    if len(summary) < 30:
        raise ValueError("Falta un resumen de la estrategia")
    return {"summary": summary[:2000], "audience": str(plan.get("audience", ""))[:600],
            "positioning": str(plan.get("positioning", ""))[:600], "channels": clean}


def save_plan(conn: psycopg.Connection, business_id: str, plan: dict[str, Any], actor: str) -> dict:
    from .businesses import record_decision

    clean = validate_plan(plan)
    n = conn.execute("UPDATE businesses SET channels=%s, updated_at=now() WHERE id=%s",
                     (json.dumps(clean["channels"]), business_id)).rowcount
    if n == 0:
        raise ValueError("Negocio inexistente")
    conn.execute("INSERT INTO artifacts (kind, title, uri, created_by) VALUES "
                 "('growth_plan', %s, %s, %s)",
                 (f"Plan de distribución {business_id}", json.dumps(clean, ensure_ascii=False), actor))
    top = ", ".join(c["name"] for c in clean["channels"] if c["priority"] == "alta") or "-"
    record_decision(conn, actor=actor, decision="growth_plan", business_id=business_id,
                    rationale=f"Canales prioritarios: {top}. {clean['summary'][:300]}")
    emit(conn, "growth.plan_saved", actor, business_id=business_id, channels=len(clean["channels"]))
    return {"channels": len(clean["channels"]), "priority_high": top,
            "unverified": [c["id"] for c in clean["channels"] if not c["in_catalog"]]}
