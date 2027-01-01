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


@router.get("/intel/overview")
def intel_overview() -> dict[str, Any]:
    with connect() as c:
        sources = c.execute(
            "SELECT s.id, s.kind, s.enabled, s.reliability, s.last_run_at, s.last_status,"
            " s.frequency_minutes, (SELECT count(*) FROM raw_items r WHERE r.source_id=s.id) AS items"
            " FROM sources s ORDER BY s.id").fetchall()
        signals = c.execute(
            "SELECT id, topic, strength, classification, evidence FROM signals "
            "WHERE kind='trend' AND created_at::date = (SELECT max(created_at::date) FROM signals WHERE kind='trend') ORDER BY strength DESC LIMIT 40"
        ).fetchall()
        pain = c.execute(
            "SELECT id, topic, strength, classification, evidence FROM signals "
            "WHERE kind='pain' AND created_at::date = (SELECT max(created_at::date) FROM signals "
            "WHERE kind='pain') ORDER BY strength DESC LIMIT 25").fetchall()
        classes = c.execute(
            "SELECT classification, count(*) AS n FROM signals WHERE kind='trend' "
            "AND created_at::date = (SELECT max(created_at::date) FROM signals WHERE kind='trend') GROUP BY 1").fetchall()
        opps = c.execute(
            "SELECT id, title, status, category, score, confidence, rank_value, created_at, "
            "review_status, review_verdict, capital_required_eur "
            "FROM opportunities ORDER BY (status='discarded'), rank_value DESC NULLS LAST, "
            "created_at DESC LIMIT 50").fetchall()
        by_status = c.execute(
            "SELECT status, count(*) AS n FROM opportunities GROUP BY 1").fetchall()
        return {"sources": sources, "signals": signals, "pain": pain, "classes": classes,
                "opportunities": opps, "by_status": by_status}


@router.get("/intel/opportunities/{opp_id}")
def opportunity_report(opp_id: str) -> dict[str, Any]:
    with connect() as c:
        o = c.execute("SELECT * FROM opportunities WHERE id=%s", (opp_id,)).fetchone()
        if not o:
            raise HTTPException(404, "Oportunidad no encontrada")
        scores = c.execute("SELECT * FROM opportunity_scores WHERE opportunity_id=%s "
                           "ORDER BY dimension", (opp_id,)).fetchall()
        items = c.execute(
            "SELECT title, url, source_id, published_at, collected_at, reliability, ai_generated "
            "FROM raw_items WHERE id IN (SELECT (jsonb_array_elements_text(evidence->'items'))"
            "::bigint FROM signals WHERE id = ANY(%s)) LIMIT 20", (o["signal_ids"],)).fetchall()
        exps = c.execute("SELECT * FROM experiments WHERE opportunity_id=%s", (opp_id,)).fetchall()
        return {"opportunity": o, "scores": scores, "evidence": items, "experiments": exps}


class OppDecision(BaseModel):
    status: str
    reason: str = Field(default="", max_length=1000)


@router.post("/intel/opportunities/{opp_id}/transition")
def opportunity_transition(opp_id: str, body: OppDecision) -> dict[str, str]:
    from .intel.pipeline import transition

    with connect() as c:
        try:
            transition(c, opp_id, body.status, actor="user", reason=body.reason)
        except (ValueError, KeyError) as exc:
            raise HTTPException(409, str(exc)) from exc
    return {"status": body.status}


class ExperimentIn(BaseModel):
    opportunity_id: str
    hypothesis: str = Field(min_length=5, max_length=500)


class MetricIn(BaseModel):
    metric: str
    value: float = Field(ge=0)
    verified: bool = False


@router.get("/experiments")
def experiments() -> list[dict[str, Any]]:
    with connect() as c:
        return c.execute(
            "SELECT e.*, o.title AS opportunity_title, "
            " (SELECT json_object_agg(metric, v) FROM (SELECT metric, sum(value) v "
            "   FROM experiment_metrics WHERE experiment_id=e.id GROUP BY metric) m) AS totals "
            "FROM experiments e JOIN opportunities o ON o.id=e.opportunity_id "
            "ORDER BY e.started_at DESC LIMIT 50").fetchall()


@router.post("/experiments")
def experiment_create(body: ExperimentIn) -> dict[str, str]:
    from .intel.validation import create_experiment

    with connect() as c:
        return {"experiment_id": create_experiment(c, body.opportunity_id, body.hypothesis)}


@router.post("/experiments/{exp_id}/metrics")
def experiment_metric(exp_id: str, body: MetricIn) -> dict[str, str]:
    from .intel.validation import record_metric

    with connect() as c:
        try:
            record_metric(c, exp_id, body.metric, body.value, body.verified)
        except Exception as exc:
            raise HTTPException(400, "Métrica inválida") from exc
    return {"status": "ok"}


@router.post("/experiments/{exp_id}/evaluate")
def experiment_evaluate(exp_id: str) -> dict[str, Any]:
    from .intel.validation import evaluate

    with connect() as c:
        try:
            return evaluate(c, exp_id)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc


@router.get("/costs/summary")
def costs_summary() -> dict[str, Any]:
    from .costs import summary

    with connect() as c:
        return summary(c)


@router.get("/learnings")
def learnings() -> list[dict[str, Any]]:
    with connect() as c:
        return c.execute("SELECT id, kind, category, statement, supporting_count, created_at "
                         "FROM learnings ORDER BY (kind='pattern') DESC, created_at DESC "
                         "LIMIT 100").fetchall()


class ReinvestIn(BaseModel):
    pct: float = Field(ge=0, le=1)
    max_cap_eur: float = Field(ge=0, le=100_000)


@router.get("/budget")
def budget_get() -> dict[str, Any]:
    from .budget import effective_cap

    with connect() as c:
        return effective_cap(c)


@router.post("/budget/reinvestment")
def budget_set(body: ReinvestIn) -> dict[str, Any]:
    from .budget import effective_cap, set_policy

    with connect() as c:
        set_policy(c, body.pct, body.max_cap_eur)
        return effective_cap(c)


@router.post("/experiments/{exp_id}/publish")
def experiment_publish(exp_id: str) -> dict[str, str]:
    """Publicación iniciada por una persona: el clic es la aprobación."""
    from .deploy import DeployError, publish_experiment

    with connect() as c:
        try:
            return {"url": publish_experiment(c, exp_id, "user")}
        except DeployError as exc:
            raise HTTPException(400, str(exc)) from exc


class StrategyIn(BaseModel):
    name: str = Field(default="personalizada", max_length=80)
    directives: list[str] = Field(default_factory=list, max_length=20)
    weights: dict[str, float] = Field(default_factory=dict)


@router.get("/strategy")
def strategy_get() -> dict[str, Any]:
    from .strategy import get_strategy

    with connect() as c:
        return get_strategy(c)


@router.post("/strategy")
def strategy_set(body: StrategyIn) -> dict[str, Any]:
    from .strategy import get_strategy, set_strategy

    with connect() as c:
        try:
            set_strategy(c, body.model_dump())
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return get_strategy(c)



class BusinessIn(BaseModel):
    name: str = Field(min_length=3, max_length=120)
    description: str = Field(default="", max_length=4000)
    sector: str | None = Field(default=None, max_length=80)
    business_model: str | None = Field(default=None, max_length=120)
    budget_eur: float = Field(default=0, ge=0, le=10_000_000)


class TransitionIn(BaseModel):
    status: str
    reason: str = Field(min_length=5, max_length=1000)


class InstructionIn(BaseModel):
    message: str = Field(min_length=3, max_length=4000)


@router.get("/portfolio")
def portfolio_overview() -> dict[str, Any]:
    from .businesses import portfolio
    from .costs import summary
    from .owners import current_owner

    owner = current_owner()
    with connect() as c:
        biz = portfolio(c, owner)
        active = [b for b in biz if b["status"] in ("operating", "optimizing", "scaling")]
        building = [b for b in biz if b["status"] in
                    ("research", "validation", "development", "ready_to_launch")]
        opps = c.execute(
            "SELECT status, count(*) AS n FROM opportunities WHERE owner_id=%s GROUP BY 1",
            (owner,)).fetchall()
        tasks = {r["status"]: r["n"] for r in c.execute(
            "SELECT status, count(*) AS n FROM tasks WHERE owner_id=%s GROUP BY 1",
            (owner,)).fetchall()}
        decisions = c.execute(
            "SELECT d.created_at, d.actor, d.decision, left(d.rationale, 200) AS rationale, "
            "b.name AS business FROM decisions d LEFT JOIN businesses b ON b.id=d.business_id "
            "WHERE d.owner_id=%s ORDER BY d.id DESC LIMIT 12", (owner,)).fetchall()
        alerts = c.execute(
            "SELECT ts, kind, payload FROM events WHERE kind IN ('budget.warning_80',"
            "'budget.exceeded_100','task.failed','source.error','payment.unsupported_currency') "
            "AND ts > now() - interval '7 days' ORDER BY id DESC LIMIT 10").fetchall()
        pending = c.execute("SELECT count(*) AS n FROM approvals WHERE status='pending' "
                            "AND owner_id=%s", (owner,)).fetchone()["n"]
        return {
            "businesses": biz,
            "kpis": {
                "active": len(active), "building": len(building),
                "opportunities_open": sum(o["n"] for o in opps if o["status"] != "discarded"),
                "revenue_eur": round(sum(b["revenue_eur"] for b in biz), 2),
                "profit_eur": round(sum(b["profit_eur"] for b in biz), 2),
                "tasks_done": tasks.get("done", 0),
                "tasks_pending": sum(tasks.get(k, 0) for k in ("pending", "ready", "running",
                                                               "awaiting_approval")),
                "pending_approvals": pending,
            },
            "costs": summary(c),
            "opportunities_by_status": opps,
            "decisions": decisions,
            "alerts": alerts,
        }


@router.post("/businesses")
def business_create(body: BusinessIn) -> dict[str, str]:
    from .businesses import create_business
    from .owners import current_owner

    with connect() as c:
        return {"id": create_business(c, actor="user", owner_id=current_owner(),
                                      **body.model_dump())}


@router.get("/businesses/{bid}")
def business_detail(bid: str) -> dict[str, Any]:
    from .businesses import pnl
    from .owners import current_owner

    with connect() as c:
        b = c.execute("SELECT * FROM businesses WHERE id=%s AND owner_id=%s",
                      (bid, current_owner())).fetchone()
        if not b:
            raise HTTPException(404, "Negocio no encontrado")
        return {
            "business": b, "pnl": pnl(c, bid),
            "products": c.execute("SELECT * FROM products WHERE business_id=%s ORDER BY created_at",
                                  (bid,)).fetchall(),
            "experiments": c.execute(
                "SELECT e.*, (SELECT json_object_agg(metric, v) FROM (SELECT metric, sum(value) v "
                "FROM experiment_metrics WHERE experiment_id=e.id GROUP BY metric) m) AS totals "
                "FROM experiments e WHERE e.opportunity_id=%s ORDER BY e.started_at DESC",
                (b["opportunity_id"],)).fetchall() if b["opportunity_id"] else [],
            "decisions": c.execute("SELECT * FROM decisions WHERE business_id=%s ORDER BY id DESC "
                                   "LIMIT 50", (bid,)).fetchall(),
            "tasks": c.execute(
                "SELECT t.id, t.type, t.agent_id, t.status, t.created_at FROM tasks t "
                "JOIN goals g ON g.id=t.goal_id WHERE g.business_id=%s ORDER BY t.created_at DESC "
                "LIMIT 50", (bid,)).fetchall(),
        }


@router.post("/businesses/{bid}/transition")
def business_transition(bid: str, body: TransitionIn) -> dict[str, str]:
    from .businesses import transition
    from .owners import current_owner

    with connect() as c:
        try:
            transition(c, bid, body.status, actor="user", reason=body.reason,
                       owner_id=current_owner())
        except (ValueError, KeyError) as exc:
            raise HTTPException(409, str(exc)) from exc
    return {"status": body.status}


@router.post("/businesses/{bid}/instruct")
def business_instruct(bid: str, body: InstructionIn) -> dict[str, str]:
    """Instrucción del usuario al CEO sobre un negocio concreto."""
    from .owners import current_owner

    with connect() as c:
        if not c.execute("SELECT 1 FROM businesses WHERE id=%s AND owner_id=%s",
                         (bid, current_owner())).fetchone():
            raise HTTPException(404, "Negocio no encontrado")
        gid = orchestrator.create_goal(c, "user", body.message, business_id=bid)
        tid, _ = orchestrator.create_task(c, gid, "ceo.plan",
                                          {"message": body.message, "business_id": bid},
                                          agent_id="ceo")
    return {"goal_id": gid, "task_id": tid}
