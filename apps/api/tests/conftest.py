import psycopg
import pytest
from psycopg.rows import dict_row

from app.config import settings


@pytest.fixture()
def conn():
    """Conexión transaccional que se revierte al terminar cada test."""
    try:
        c = psycopg.connect(settings.database_url, row_factory=dict_row)
    except psycopg.OperationalError:
        pytest.skip("Postgres no disponible")
    yield c
    c.rollback()
    c.close()
