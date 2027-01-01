"""Publicación de landings en Cloudflare Pages (herramienta oficial wrangler).

Es una acción CONDICIONADA: solo se ejecuta tras aprobación humana. El token tiene permisos
mínimos (solo Pages) y se pasa por entorno al subproceso, nunca por argumentos ni logs.
"""

import json
import os
import shutil
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

from .config import ROOT, settings  # noqa: F401  (settings carga .env al entorno)


class DeployError(Exception):
    pass


def _cf(path: str, method: str = "GET", body: dict | None = None) -> dict:
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "")
    acc = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "")
    if not token or not acc:
        raise DeployError("Faltan CLOUDFLARE_API_TOKEN o CLOUDFLARE_ACCOUNT_ID")
    req = urllib.request.Request(
        f"https://api.cloudflare.com/client/v4/accounts/{acc}{path}", method=method,
        data=json.dumps(body).encode() if body else None,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        return json.load(urllib.request.urlopen(req, timeout=30))
    except urllib.error.HTTPError as e:
        raise DeployError(f"Cloudflare API {e.code}") from e


def ensure_project(name: str) -> None:
    projects = _cf("/pages/projects").get("result", [])
    if name not in {p["name"] for p in projects}:
        _cf("/pages/projects", "POST", {"name": name, "production_branch": "main"})


def publish(folder: Path, project: str) -> str:
    """Sube una carpeta estática. Devuelve la URL pública."""
    if not (folder / "index.html").exists():
        raise DeployError("La carpeta no contiene index.html")
    npx = shutil.which("npx") or str(Path.home() / ".local/node/bin/npx")
    ensure_project(project)
    env = {**os.environ, "CI": "1", "WRANGLER_SEND_METRICS": "false"}
    r = subprocess.run(
        [npx, "--yes", "wrangler@latest", "pages", "deploy", str(folder),
         "--project-name", project, "--branch", "main", "--commit-dirty=true"],
        capture_output=True, text=True, timeout=300, env=env, check=False)
    if r.returncode != 0:
        tail = (r.stderr or r.stdout)[-300:]
        raise DeployError(f"wrangler falló: {tail.replace(os.environ.get('CLOUDFLARE_API_TOKEN','~'), '***')}")
    for word in (r.stdout + r.stderr).split():
        if word.startswith("https://") and ".pages.dev" in word:
            return word.strip()
    return f"https://{project}.pages.dev"


ROOT_PAGE = ("<!doctype html><meta charset=utf-8><meta name=robots content=noindex>"
             "<title>.</title>")


def pages_project_for(owner_id: str) -> str:
    from .owners import FOUNDER_ID

    base = settings.cloudflare_pages_project
    return base if owner_id == FOUNDER_ID else f"{base}-{owner_id.replace('-', '')[:10]}"


def publish_experiment(conn, experiment_id: str, actor: str) -> str:
    """Publica la landing de un experimento junto con las ya publicadas. Acción condicionada:
    el llamador debe haber obtenido aprobación humana (clic del usuario o aprobación consumida)."""
    import tempfile

    from .audit import write_audit
    from .events import emit
    from .landing import SITES_DIR

    exp = conn.execute("SELECT id, owner_id, landing_path, checkout_url, checkout_live "
                       "FROM experiments WHERE id=%s", (experiment_id,)).fetchone()
    if exp is None or not exp["landing_path"]:
        raise DeployError("Experimento sin landing")
    if exp["checkout_url"] and not exp["checkout_live"]:
        raise DeployError("El enlace de pago es del modo de PRUEBAS de Stripe: no se publica. "
                          "Crea el enlace con una clave live para publicar")
    src = Path(exp["landing_path"]).resolve().parent
    if SITES_DIR.resolve() not in src.parents:  # evita rutas fuera de sites/
        raise DeployError("Ruta de landing no permitida")
    project = pages_project_for(str(exp["owner_id"]))
    # Cada propietario tiene su proyecto: publicar nunca retira landings de otros usuarios.
    others = conn.execute(
        "SELECT landing_path FROM experiments WHERE published_at IS NOT NULL AND id<>%s "
        "AND owner_id=%s", (experiment_id, exp["owner_id"])).fetchall()
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        (stage / "index.html").write_text(ROOT_PAGE)
        for folder in [src] + [Path(o["landing_path"]).resolve().parent for o in others]:
            if folder.exists() and SITES_DIR.resolve() in folder.parents:
                shutil.copytree(folder, stage / folder.name, dirs_exist_ok=True)
        publish(stage, project)
    url = f"https://{project}.pages.dev/{src.name}/"
    conn.execute("UPDATE experiments SET published_url=%s, published_at=now() WHERE id=%s",
                 (url, experiment_id))
    write_audit(conn, actor=actor, tool="landing.publish", action="publish", decision="allowed",
                input_={"experiment_id": experiment_id, "url": url})
    emit(conn, "landing.published", actor, experiment_id=experiment_id, url=url)
    return url
