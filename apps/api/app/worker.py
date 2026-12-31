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
                if execute_next(c, router, manifest):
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


def main(poll_seconds: float = 2.0) -> None:
    logging.basicConfig(level=logging.INFO)
    manifests = load_manifests()
    with connect() as c:
        sync_to_db(c, manifests)
        seed_sources(c)
    router = ModelRouter()
    log.info("Worker iniciado con %d agentes", len(manifests))
    while True:
        work = tick(router, manifests) + intel_tick()
        if work == 0:
            time.sleep(poll_seconds)


if __name__ == "__main__":
    main()
