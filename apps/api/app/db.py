from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row

from .config import settings


@contextmanager
def connect() -> Iterator[psycopg.Connection]:
    """Conexión del SISTEMA (ve todos los propietarios). Solo para worker, ingesta y webhooks.
    Confirma al salir sin error; revierte si hay excepción."""
    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
        yield conn


def enter_scope(conn: psycopg.Connection, owner_id: str, role: str = "member") -> None:
    """A partir de aquí la conexión actúa como un usuario: rol abe_app y RLS activos.
    Dura toda la sesión de la conexión (sobrevive a commits) hasta leave_scope()."""
    conn.execute("SET ROLE abe_app")
    conn.execute("SELECT set_config('app.owner_id', %s, false), set_config('app.role', %s, false)",
                 (owner_id, role))


def leave_scope(conn: psycopg.Connection) -> None:
    conn.execute("RESET ROLE")
    conn.execute("SELECT set_config('app.owner_id', '', false), set_config('app.role', '', false)")


@contextmanager
def connect_as(owner_id: str, role: str = "member") -> Iterator[psycopg.Connection]:
    """Conexión de USUARIO: cada consulta solo ve y escribe filas de ese propietario
    (los administradores ven todo). El aislamiento lo garantiza Postgres, no el código."""
    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
        enter_scope(conn, owner_id, role)
        yield conn
