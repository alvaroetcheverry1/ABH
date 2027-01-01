"""Propietarios. Hoy solo existe el fundador; la API recibe el propietario de la sesión.

Antes de dar acceso a un segundo usuario hace falta: autenticación por usuario y Row-Level
Security en Postgres para que el aislamiento no dependa solo del código (ver docs).
"""

FOUNDER_ID = "00000000-0000-0000-0000-000000000001"


def current_owner() -> str:
    return FOUNDER_ID
