"""Los tests usan su propia base de datos (<nombre>_test), nunca la del sistema en marcha.

Así no compiten con el worker (gasto, tareas) ni dejan datos de prueba en desarrollo.
Se fija DATABASE_URL antes de importar la app para que toda la configuración la use.
"""

import os
from pathlib import Path
from urllib.parse import urlparse, urlunparse


def _base_url() -> str:
    if os.environ.get("DATABASE_URL"):
        return os.environ["DATABASE_URL"]
    env = Path(__file__).resolve().parents[3] / ".env"
    for line in env.read_text().splitlines() if env.exists() else []:
        if line.startswith("DATABASE_URL="):
            return line.split("=", 1)[1].strip()
    return "postgresql://abe:abe_local_dev@localhost:5432/abe"


_BASE = urlparse(_base_url())
TEST_DB = (_BASE.path.lstrip("/") or "abe") + "_test"
os.environ["DATABASE_URL"] = urlunparse(_BASE._replace(path="/" + TEST_DB))

import psycopg
import pytest
from psycopg.rows import dict_row


def _ensure_test_database() -> bool:
    admin = urlunparse(_BASE._replace(path="/postgres"))
    try:
        with psycopg.connect(admin, autocommit=True) as c:
            exists = c.execute("SELECT 1 FROM pg_database WHERE datname=%s", (TEST_DB,)).fetchone()
            if not exists:
                c.execute(f'CREATE DATABASE "{TEST_DB}"')
    except psycopg.OperationalError:
        return False
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    command.upgrade(cfg, "head")
    # Igual que al arrancar el worker: agentes, herramientas y permisos registrados.
    from app.agents.manifest import load_manifests, sync_to_db

    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as c:
        sync_to_db(c, load_manifests())
    return True


DB_READY = _ensure_test_database()

from app.config import settings

assert settings.database_url.endswith("/" + TEST_DB), "los tests no deben usar la base real"


@pytest.fixture()
def conn():
    """Conexión transaccional que se revierte al terminar cada test."""
    if not DB_READY:
        pytest.skip("Postgres no disponible")
    c = psycopg.connect(settings.database_url, row_factory=dict_row)
    yield c
    c.rollback()
    c.close()
