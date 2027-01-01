"""Gestión de usuarios desde la Terminal (las contraseñas se piden sin mostrarlas).

  uv run python -m app.users_cli set-founder-email tu@email.com
  uv run python -m app.users_cli set-password tu@email.com
  uv run python -m app.users_cli create "Nombre" persona@email.com [--share 10]
"""

import getpass
import sys

from .auth import AuthError, create_user, set_password
from .db import connect
from .owners import FOUNDER_ID


def _ask() -> str:
    p1 = getpass.getpass("Contraseña (mínimo 12 caracteres): ")
    if p1 != getpass.getpass("Repite la contraseña: "):
        raise AuthError("Las contraseñas no coinciden")
    return p1


def main(argv: list[str]) -> int:
    try:
        if len(argv) == 2 and argv[0] == "set-founder-email":
            with connect() as c:
                c.execute("UPDATE owners SET email=lower(%s) WHERE id=%s", (argv[1], FOUNDER_ID))
            print("Email del fundador guardado.")
        elif len(argv) == 2 and argv[0] == "set-password":
            pw = _ask()
            with connect() as c:
                set_password(c, argv[1], pw)
            print("Contraseña guardada. Se han cerrado las sesiones anteriores.")
        elif len(argv) >= 3 and argv[0] == "create":
            share = float(argv[argv.index("--share") + 1]) if "--share" in argv else 0
            pw = _ask()
            with connect() as c:
                uid = create_user(c, argv[1], argv[2], pw, "member", share)
            print(f"Usuario creado: {uid}")
        else:
            print(__doc__)
            return 1
    except AuthError as exc:
        print(f"Error: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
