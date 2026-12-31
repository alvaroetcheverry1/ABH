"""Ingesta con detección de cambios: no se reanaliza contenido idéntico."""

from dataclasses import dataclass

import psycopg

from ..events import emit
from .connectors import CONNECTORS, Item


@dataclass
class IngestStats:
    new: int = 0
    changed: int = 0
    unchanged: int = 0


def ingest_items(
    conn: psycopg.Connection, source_id: str, items: list[Item], *, ai_generated: bool = False
) -> IngestStats:
    src = conn.execute("SELECT reliability FROM sources WHERE id=%s", (source_id,)).fetchone()
    if src is None:
        raise ValueError(f"Fuente desconocida: {source_id}")
    stats = IngestStats()
    for it in items:
        row = conn.execute(
            "SELECT id, content_hash FROM raw_items WHERE source_id=%s AND external_id=%s",
            (source_id, it.external_id),
        ).fetchone()
        import json

        if row is None:
            conn.execute(
                "INSERT INTO raw_items (source_id, external_id, url, title, content, metadata,"
                " published_at, content_hash, reliability, ai_generated) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (source_id, it.external_id, it.url, it.title, it.content,
                 json.dumps(it.metadata, default=str), it.published_at, it.content_hash,
                 src["reliability"], ai_generated),
            )
            stats.new += 1
        elif row["content_hash"] != it.content_hash:
            conn.execute(
                "UPDATE raw_items SET title=%s, content=%s, metadata=%s, content_hash=%s,"
                " collected_at=now() WHERE id=%s",
                (it.title, it.content, json.dumps(it.metadata, default=str), it.content_hash,
                 row["id"]),
            )
            stats.changed += 1
        else:
            conn.execute(  # solo actualiza métricas (p. ej. puntos de HN), sin marcar cambio
                "UPDATE raw_items SET metadata=%s WHERE id=%s",
                (json.dumps(it.metadata, default=str), row["id"]),
            )
            stats.unchanged += 1
    return stats


def run_source(conn: psycopg.Connection, source_id: str, client=None) -> IngestStats:
    src = conn.execute("SELECT * FROM sources WHERE id=%s", (source_id,)).fetchone()
    if src is None or not src["enabled"]:
        raise ValueError("Fuente inexistente o desactivada")
    try:
        items = CONNECTORS[src["kind"]](src["config"], client)
        stats = ingest_items(conn, source_id, items)
        status = "ok"
    except Exception as exc:
        conn.execute("UPDATE sources SET last_run_at=now(), last_status=%s WHERE id=%s",
                     (f"error: {type(exc).__name__}", source_id))
        emit(conn, "source.error", "intel", source=source_id, error=type(exc).__name__)
        raise
    conn.execute("UPDATE sources SET last_run_at=now(), last_status=%s WHERE id=%s",
                 (status, source_id))
    emit(conn, "source.ingested", "intel", source=source_id, new=stats.new,
         changed=stats.changed, unchanged=stats.unchanged)
    return stats


def due_sources(conn: psycopg.Connection) -> list[str]:
    """Fuentes cuya frecuencia ya venció (evita consultas innecesarias)."""
    rows = conn.execute(
        "SELECT id FROM sources WHERE enabled AND (last_run_at IS NULL OR "
        "last_run_at + make_interval(mins => frequency_minutes) <= now()) ORDER BY id"
    ).fetchall()
    return [r["id"] for r in rows]
