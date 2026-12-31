"""API del dashboard. Toda petición exige el token (evita ataques desde webs externas)."""

import hmac
import json
import time
from collections.abc import Iterator
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from . import control, orchestrator, policy
from .config import settings
from .db import connect
from .llm.router import ModelRouter


def require_token(x_abe_token: str | None = Header(default=None)) -> None:
    expected = settings.abe_api_token
    if not expected or not x_abe_token or not hmac.compare_digest(x_abe_token, expected):
        raise HTTPException(status_code=401, detail="Token inválido")


router = APIRouter(prefix="/api", dependencies=[Depends(require_token)])


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


class DecisionIn(BaseModel):
    approve: bool
    note: str = Field(default="", max_length=1000)


@router.get("/overview")
def overview() -> dict[str, Any]:
    with connect() as c:
        tasks = {r["status"]: r["n"] for r in c.execute(
            "SELECT status, count(*) AS n FROM tasks GROUP BY status").fetchall()}
        pending = c.execute(
            "SELECT count(*) AS n FROM approvals WHERE status='pending'").fetchone()["n"]
        spend = ModelRouter(config={"tiers": {}, "usd_to_eur": 1}).month_spend(c)
        agents = c.execute(
            "SELECT a.id, a.department, a.enabled, "
            " count(t.id) FILTER (WHERE t.status='running') AS running "
            "FROM agents a LEFT JOIN tasks t ON t.agent_id=a.id GROUP BY a.id ORDER BY a.id"
        ).fetchall()
        return {
            "paused": control.is_paused(c),
            "month_spend_eur": spend,
            "monthly_cap_eur": settings.monthly_cap_eur,
            "tasks": tasks,
            "pending_approvals": pending,
            "agents": agents,
        }


@router.get("/events")
def events(after: int = 0, limit: int = Query(100, le=500)) -> list[dict[str, Any]]:
    with connect() as c:
        return c.execute(
            "SELECT * FROM (SELECT * FROM events WHERE id > %s ORDER BY id DESC LIMIT %s) s "
            "ORDER BY id", (after, limit)).fetchall()


@router.get("/events/stream")
def stream(after: int = 0) -> StreamingResponse:
    def gen() -> Iterator[str]:
        last = after
        while True:
            with connect() as c:
                rows = c.execute(
                    "SELECT * FROM events WHERE id > %s ORDER BY id LIMIT 200", (last,)
                ).fetchall()
            for r in rows:
                last = r["id"]
                yield f"id: {last}\ndata: {json.dumps(r, default=str)}\n\n"
            if not rows:
                yield ": keepalive\n\n"
            time.sleep(1)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache"})


@router.get("/tasks")
def tasks(goal_id: str | None = None, limit: int = Query(100, le=500)) -> list[dict[str, Any]]:
    with connect() as c:
        if goal_id:
            return c.execute("SELECT * FROM tasks WHERE goal_id=%s ORDER BY created_at",
                             (goal_id,)).fetchall()
        return c.execute("SELECT * FROM tasks ORDER BY created_at DESC LIMIT %s",
                         (limit,)).fetchall()


@router.get("/goals")
def goals() -> list[dict[str, Any]]:
    with connect() as c:
        return c.execute("SELECT * FROM goals ORDER BY created_at DESC LIMIT 50").fetchall()


@router.get("/tasks/{task_id}")
def task_detail(task_id: str) -> dict[str, Any]:
    with connect() as c:
        t = c.execute("SELECT * FROM tasks WHERE id=%s", (task_id,)).fetchone()
        if not t:
            raise HTTPException(404, "Tarea no encontrada")
        ev = c.execute("SELECT * FROM events WHERE task_id=%s ORDER BY id", (task_id,)).fetchall()
        calls = c.execute("SELECT * FROM llm_calls WHERE task_id=%s ORDER BY id",
                          (task_id,)).fetchall()
        return {"task": t, "events": ev, "llm_calls": calls}


@router.get("/approvals")
def approvals(status: str = "pending") -> list[dict[str, Any]]:
    with connect() as c:
        return c.execute("SELECT * FROM approvals WHERE status=%s ORDER BY created_at DESC",
                         (status,)).fetchall()


@router.post("/approvals/{approval_id}/decide")
def decide(approval_id: str, body: DecisionIn) -> dict[str, str]:
    with connect() as c:
        try:
            policy.decide_approval(c, approval_id, body.approve, body.note)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
    return {"status": "approved" if body.approve else "rejected"}


@router.post("/control/pause")
def pause() -> dict[str, bool]:
    with connect() as c:
        control.set_paused(c, True)
    return {"paused": True}


@router.post("/control/resume")
def resume() -> dict[str, bool]:
    with connect() as c:
        control.set_paused(c, False)
    return {"paused": False}


@router.post("/agents/{agent_id}/{state}")
def toggle_agent(agent_id: str, state: str) -> dict[str, Any]:
    if state not in ("enable", "disable"):
        raise HTTPException(404)
    with connect() as c:
        control.set_agent_enabled(c, agent_id, state == "enable")
    return {"agent": agent_id, "enabled": state == "enable"}


@router.get("/costs")
def costs() -> dict[str, Any]:
    with connect() as c:
        by_agent = c.execute(
            "SELECT COALESCE(agent_id,'-') AS agent, count(*) AS calls, sum(cost_eur) AS eur "
            "FROM llm_calls WHERE ts >= date_trunc('month', now()) GROUP BY 1 ORDER BY eur DESC"
        ).fetchall()
        by_model = c.execute(
            "SELECT model, count(*) AS calls, sum(tokens_in) AS tin, sum(tokens_out) AS tout, "
            "sum(cost_eur) AS eur FROM llm_calls WHERE ts >= date_trunc('month', now()) "
            "GROUP BY 1 ORDER BY eur DESC"
        ).fetchall()
        return {"by_agent": by_agent, "by_model": by_model}


@router.get("/audit")
def audit(limit: int = Query(100, le=500)) -> list[dict[str, Any]]:
    with connect() as c:
        return c.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT %s", (limit,)).fetchall()


@router.get("/memories")
def memories(limit: int = Query(100, le=500)) -> list[dict[str, Any]]:
    with connect() as c:
        return c.execute(
            "SELECT id, scope, scope_id, content, provenance, confidence, created_at "
            "FROM memories ORDER BY created_at DESC LIMIT %s", (limit,)).fetchall()


@router.post("/chat")
def chat(body: ChatIn) -> dict[str, str]:
    """Mensaje al CEO: crea un objetivo y una tarea de planificación asignada al CEO."""
    with connect() as c:
        gid = orchestrator.create_goal(c, "user", body.message)
        tid, _ = orchestrator.create_task(
            c, gid, "ceo.plan", {"message": body.message}, agent_id="ceo")
    return {"goal_id": gid, "task_id": tid}
