#!/usr/bin/env bash
# Arranca / detiene el entorno local: Docker (Colima) + Postgres + API + worker + web.
# Uso: scripts/dev.sh start|stop|status
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$HOME/.local/bin:$PATH"
ROOT=$(pwd); RUN="$ROOT/.run"; mkdir -p "$RUN"

start_bg() { # nombre, directorio, comando...
  local name=$1 dir=$2; shift 2
  if [ -f "$RUN/$name.pid" ] && kill -0 "$(cat "$RUN/$name.pid")" 2>/dev/null; then
    echo "$name ya está en marcha"; return
  fi
  (cd "$ROOT/$dir" && nohup "$@" > "$RUN/$name.log" 2>&1 < /dev/null & echo $! > "$RUN/$name.pid")
  echo "$name iniciado"
}

case "${1:-}" in
  start)
    colima status >/dev/null 2>&1 || colima start --cpu 2 --memory 4 --disk 30 --vm-type vz
    docker compose --env-file .env -f infra/docker-compose.yml up -d
    (cd apps/api && uv run alembic upgrade head)
    start_bg api apps/api uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
    start_bg worker apps/api uv run python -m app.worker
    start_bg web apps/web pnpm exec next start -H 127.0.0.1 -p 3000
    echo "Dashboard: http://127.0.0.1:3000"
    ;;
  stop)
    for n in web worker api; do
      [ -f "$RUN/$n.pid" ] && kill "$(cat "$RUN/$n.pid")" 2>/dev/null || true
      rm -f "$RUN/$n.pid"
    done
    echo "Procesos detenidos (Postgres y Colima siguen activos)"
    ;;
  status)
    for n in api worker web; do
      if [ -f "$RUN/$n.pid" ] && kill -0 "$(cat "$RUN/$n.pid")" 2>/dev/null; then echo "$n: activo"; else echo "$n: parado"; fi
    done
    ;;
  *) echo "Uso: $0 start|stop|status"; exit 1;;
esac
