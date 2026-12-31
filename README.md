# Autonomous Business Ecosystem

Diseño: `docs/ARQUITECTURA.md` y `docs/FASE1_DISENO.md`.

## Arranque local
1. `cp .env.example .env` y ajusta valores.
2. `docker compose --env-file .env -f infra/docker-compose.yml up -d`
3. `cd apps/api && uv run pytest && uv run uvicorn app.main:app --reload`
