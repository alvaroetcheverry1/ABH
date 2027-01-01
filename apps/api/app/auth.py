"""Usuarios y sesiones. Contraseñas con scrypt (biblioteca estándar); sesiones con token
aleatorio del que solo se guarda el hash; límite de intentos fallidos por email."""

import hashlib
import hmac
import secrets
from dataclasses import dataclass

import psycopg

SCRYPT = {"n": 2**14, "r": 8, "p": 1}
SESSION_DAYS = 14
MAX_FAILED = 5
WINDOW_MIN = 15
MIN_PASSWORD = 12


class AuthError(Exception):
    pass


@dataclass
class User:
    id: str
    name: str
    email: str | None
    role: str


def hash_password(password: str) -> str:
    if len(password) < MIN_PASSWORD:
        raise AuthError(f"La contraseña debe tener al menos {MIN_PASSWORD} caracteres")
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(password.encode(), salt=salt, dklen=32, **SCRYPT)
    return f"scrypt${SCRYPT['n']}${SCRYPT['r']}${SCRYPT['p']}${salt.hex()}${h.hex()}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored or not stored.startswith("scrypt$"):
        hashlib.scrypt(b"x", salt=b"0" * 16, dklen=32, **SCRYPT)  # mismo coste: sin pistas
        return False
    _, n, r, p, salt, h = stored.split("$")
    calc = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), dklen=32,
                          n=int(n), r=int(r), p=int(p))
    return hmac.compare_digest(calc.hex(), h)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def set_password(conn: psycopg.Connection, email: str, password: str) -> None:
    n = conn.execute("UPDATE owners SET password_hash=%s WHERE lower(email)=lower(%s)",
                     (hash_password(password), email)).rowcount
    if n == 0:
        raise AuthError("No existe ningún usuario con ese email")
    conn.execute("UPDATE sessions SET revoked_at=now() WHERE revoked_at IS NULL AND owner_id = "
                 "(SELECT id FROM owners WHERE lower(email)=lower(%s))", (email,))


def create_user(conn: psycopg.Connection, name: str, email: str, password: str,
                role: str = "member", revenue_share_pct: float = 0) -> str:
    if role not in ("admin", "member"):
        raise AuthError("Rol inválido")
    row = conn.execute(
        "INSERT INTO owners (name, email, role, revenue_share_pct, password_hash) "
        "VALUES (%s, lower(%s), %s, %s, %s) RETURNING id",
        (name, email, role, revenue_share_pct, hash_password(password))).fetchone()
    return str(row["id"])


def login(conn: psycopg.Connection, email: str, password: str) -> str:
    """Devuelve el token de sesión. Mensaje de error único para no revelar qué falló."""
    email = email.strip().lower()
    failed = conn.execute(
        "SELECT count(*) AS n FROM login_attempts WHERE email=%s AND NOT ok "
        "AND ts > now() - make_interval(mins => %s)", (email, WINDOW_MIN)).fetchone()["n"]
    if failed >= MAX_FAILED:
        raise AuthError(f"Demasiados intentos. Espera {WINDOW_MIN} minutos.")
    u = conn.execute("SELECT id, password_hash, status FROM owners WHERE lower(email)=%s",
                     (email,)).fetchone()
    ok = bool(u) and verify_password(password, u["password_hash"]) and u["status"] == "active"
    if not u:
        verify_password(password, None)
    conn.execute("INSERT INTO login_attempts (email, ok) VALUES (%s, %s)", (email, ok))
    if not ok:
        raise AuthError("Email o contraseña incorrectos")
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO sessions (token_hash, owner_id, expires_at) VALUES "
                 "(%s, %s, now() + make_interval(days => %s))",
                 (_token_hash(token), u["id"], SESSION_DAYS))
    return token


def resolve(conn: psycopg.Connection, token: str | None) -> User | None:
    if not token or len(token) > 200:
        return None
    r = conn.execute(
        "SELECT o.id, o.name, o.email, o.role FROM sessions s JOIN owners o ON o.id=s.owner_id "
        "WHERE s.token_hash=%s AND s.revoked_at IS NULL AND s.expires_at > now() "
        "AND o.status='active'", (_token_hash(token),)).fetchone()
    return User(str(r["id"]), r["name"], r["email"], r["role"]) if r else None


def logout(conn: psycopg.Connection, token: str) -> None:
    conn.execute("UPDATE sessions SET revoked_at=now() WHERE token_hash=%s", (_token_hash(token),))
