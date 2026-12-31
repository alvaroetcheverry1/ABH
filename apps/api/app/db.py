from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row

from .config import settings


@contextmanager
def connect() -> Iterator[psycopg.Connection]:
    """Conexión con filas como dict. Confirma al salir sin error; revierte si hay excepción."""
    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
        yield conn
