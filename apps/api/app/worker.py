"""Proceso que ejecuta agentes de forma continua: `uv run python -m app.worker`."""

import logging
import time

from .agents.manifest import load_manifests, sync_to_db
from .agents.runtime import execute_next
from .db import connect
from .intel.ingest import due_sources, run_source
from .intel.sources_seed import seed_sources
from .llm.router import ModelRouter
from .orchestrator import promote_ready, reap_expired

log = logging.getLogger("abe.worker")


def tick(router: ModelRouter, manifests: dict) -> int:
    """Un ciclo: recupera tareas caducadas y ejecuta una tarea por agente."""
    done = 0
    with connect() as c:
        reap_expired(c)
        promote_ready(c)
    for manifest in manifests.values():
        try:
            with connect() as c:
                if execute_next(c, router, manifest, checkpoint=True):
                    done += 1
        except Exception:
            log.exception("Fallo ejecutando %s", manifest["id"])
    return done


def intel_tick() -> int:
    """Ingesta las fuentes cuya frecuencia ya venció. Un fallo no afecta a las demás."""
    with connect() as c:
        due = due_sources(c)
    n = 0
    for sid in due:
        try:
            with connect() as c:
                run_source(c, sid)
            n += 1
        except Exception:
            log.exception("Fuente %s falló", sid)
            with connect() as c:  # registra el intento para no reintentar en bucle
                c.execute("UPDATE sources SET last_run_at=now() WHERE id=%s", (sid,))
    return n


def schedule_discovery() -> None:
    """Una vez al día: recalcula señales y crea la tarea de descubrimiento (sin duplicar)."""
    import hashlib
    from datetime import date

    from . import orchestrator
    from .intel.signals import detect_signals

    key = hashlib.sha256(f"discovery|{date.today()}".encode()).hexdigest()
    with connect() as c:
        if c.execute("SELECT 1 FROM tasks WHERE idempotency_key=%s", (key,)).fetchone():
            return
        detect_signals(c)
        gid = orchestrator.create_goal(c, "scheduler", "Descubrimiento diario de oportunidades")
        orchestrator.create_task(c, gid, "discovery.run", {"date": str(date.today())},
                                 agent_id="opportunity.discovery", key=key)


def schedule_reviews() -> None:
    """Crea hasta 3 revisiones cruzadas por ciclo para oportunidades nuevas ya puntuadas."""
    from . import orchestrator
    from .intel.review import pending_reviews

    with connect() as c:
        for oid in pending_reviews(c):
            gid = orchestrator.create_goal(c, "scheduler", "Revisión cruzada de oportunidad")
            orchestrator.create_task(c, gid, "review.run", {"opportunity_id": oid},
                                     agent_id="opportunity.reviewer",
                                     key=f"review|{oid}")


_last_poll = 0.0


def stripe_tick() -> None:
    """Cada 5 minutos: ventas y reembolsos de Stripe (sin necesidad de dirección pública)."""
    global _last_poll
    from .stripe_poll import INTERVAL_S, poll

    if time.monotonic() - _last_poll < INTERVAL_S:
        return
    _last_poll = time.monotonic()
    try:
        with connect() as c:
            poll(c)
    except Exception:
        log.exception("Consulta a Stripe fallida")


_last_gumroad = 0.0


def gumroad_tick() -> None:
    """Cada 10 minutos: ventas de productos publicados por el sistema en Gumroad."""
    global _last_gumroad
    from .gumroad import INTERVAL_S, poll_sales

    if time.monotonic() - _last_gumroad < INTERVAL_S:
        return
    _last_gumroad = time.monotonic()
    try:
        with connect() as c:
            poll_sales(c)
    except Exception:
        log.exception("Consulta a Gumroad fallida")


def maintenance_tick() -> None:
    """Tareas periódicas baratas y deterministas: alertas de coste y aprendizajes."""
    from .costs import check_alerts
    from .intel.collective import extract_patterns

    with connect() as c:
        check_alerts(c)
        extract_patterns(c)


def main(poll_seconds: float = 2.0) -> None:
    logging.basicConfig(level=logging.INFO)
    manifests = load_manifests()
    with connect() as c:
        sync_to_db(c, manifests)
        seed_sources(c)
    router = ModelRouter()
    log.info("Worker iniciado con %d agentes", len(manifests))
    while True:
        work = intel_tick()
        schedule_discovery()
        maintenance_tick()
        stripe_tick()
        gumroad_tick()
        schedule_reviews()
        work += tick(router, manifests)
        if work == 0:
            time.sleep(poll_seconds)


if __name__ == "__main__":
    main()
