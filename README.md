# Autonomous Business Ecosystem

Diseño: `docs/ARQUITECTURA.md` y `docs/FASE1_DISENO.md`.

## Estado
Fase 1 ("el cerebro") implementada: router de modelos con tope de gasto, orquestador, motor de
políticas con aprobaciones y auditoría encadenada, runtime de agentes (CEO, investigador,
desarrollador), sandbox Docker sin red, API protegida por token y dashboard.

## Arranque
```
cp .env.example .env          # rellena claves (opcional) y ABE_API_TOKEN
scripts/dev.sh start          # Colima, Postgres, migraciones, API, worker y web
open http://127.0.0.1:3000
scripts/dev.sh stop
```
- Modelos locales: `ollama serve` y `ollama pull qwen2.5:3b` (gratis).
- Claves opcionales en `.env`: `GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`,
  `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`. Sin claves el sistema usa solo modelos locales.
- La web necesita `apps/web/.env.local` con `ABE_API_URL` y `ABE_API_TOKEN` (mismo valor que `.env`).

## Tests
`cd apps/api && uv run pytest` (necesita Postgres y Docker levantados).

## Copias de seguridad
`scripts/backup.sh backup` y `scripts/backup.sh restore <archivo>`.
