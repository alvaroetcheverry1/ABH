import pytest

from app import auth


def test_password_hashing():
    h = auth.hash_password("una contraseña larga")
    assert h.startswith("scrypt$") and "una contraseña" not in h
    assert auth.verify_password("una contraseña larga", h)
    assert not auth.verify_password("otra contraseña larga", h)
    assert not auth.verify_password("x", None)
    with pytest.raises(auth.AuthError):
        auth.hash_password("corta")


def test_login_session_and_logout(conn):
    uid = auth.create_user(conn, "Ana", "Ana@Example.com", "contraseña muy segura")
    token = auth.login(conn, "ana@example.com", "contraseña muy segura")
    u = auth.resolve(conn, token)
    assert u and u.id == uid and u.role == "member"
    stored = conn.execute("SELECT token_hash FROM sessions WHERE owner_id=%s", (uid,)).fetchone()
    assert stored["token_hash"] != token  # solo se guarda el hash
    auth.logout(conn, token)
    assert auth.resolve(conn, token) is None


def test_wrong_password_and_unknown_user_give_same_error(conn):
    auth.create_user(conn, "Bea", "bea@example.com", "contraseña muy segura")
    with pytest.raises(auth.AuthError, match="incorrectos"):
        auth.login(conn, "bea@example.com", "mala contraseña larga")
    with pytest.raises(auth.AuthError, match="incorrectos"):
        auth.login(conn, "nadie@example.com", "mala contraseña larga")


def test_rate_limit_after_repeated_failures(conn):
    auth.create_user(conn, "Carla", "carla@example.com", "contraseña muy segura")
    for _ in range(auth.MAX_FAILED):
        with pytest.raises(auth.AuthError):
            auth.login(conn, "carla@example.com", "intento incorrecto")
    with pytest.raises(auth.AuthError, match="Demasiados"):
        auth.login(conn, "carla@example.com", "contraseña muy segura")  # ni con la buena


def test_suspended_user_cannot_login_and_sessions_die(conn):
    uid = auth.create_user(conn, "Dani", "dani@example.com", "contraseña muy segura")
    token = auth.login(conn, "dani@example.com", "contraseña muy segura")
    conn.execute("UPDATE owners SET status='suspended' WHERE id=%s", (uid,))
    assert auth.resolve(conn, token) is None
    with pytest.raises(auth.AuthError):
        auth.login(conn, "dani@example.com", "contraseña muy segura")


def test_password_change_revokes_sessions(conn):
    auth.create_user(conn, "Eva", "eva@example.com", "contraseña muy segura")
    token = auth.login(conn, "eva@example.com", "contraseña muy segura")
    auth.set_password(conn, "eva@example.com", "otra contraseña segura")
    assert auth.resolve(conn, token) is None


def test_garbage_tokens_are_rejected(conn):
    assert auth.resolve(conn, None) is None
    assert auth.resolve(conn, "x" * 500) is None
    assert auth.resolve(conn, "no-existe") is None
