#!/usr/bin/env bash
# Copia de seguridad de Postgres. Uso: scripts/backup.sh backup | restore <archivo> [base_destino]
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$HOME/.local/bin:$PATH"
C=infra-postgres-1
case "${1:-}" in
  backup)
    mkdir -p infra/backups
    f="infra/backups/abe-$(date +%Y%m%d-%H%M%S).sql.gz"
    docker exec "$C" pg_dump -U abe -d abe --no-owner | gzip > "$f"
    chmod 600 "$f"; echo "$f"
    ;;
  restore)
    f=${2:?archivo}; db=${3:-abe_restore_test}
    docker exec "$C" psql -U abe -d postgres -qc "DROP DATABASE IF EXISTS $db" -c "CREATE DATABASE $db"
    gunzip -c "$f" | docker exec -i "$C" psql -U abe -d "$db" -q -v ON_ERROR_STOP=1 >/dev/null
    echo "restaurado en base '$db'"
    ;;
  *) echo "Uso: $0 backup | restore <archivo> [base]"; exit 1;;
esac
