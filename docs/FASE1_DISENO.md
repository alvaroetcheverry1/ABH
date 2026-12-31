# Fase 0 y Fase 1: diseño detallado (borrador v0.1)

Contexto confirmado: SL en España, presupuesto de IA bajo y creciente con los ingresos, desarrollo en Mac y después VPS, aprobaciones manuales por parte del usuario, ambición de venta global. Stack: Python/FastAPI, PostgreSQL + pgvector, LiteLLM, Next.js.

---

## 1. Implicaciones de "SL en España + venta global"

No es asesoramiento legal. Hay que validarlo con tu gestor.

- **Cobrar a nivel global:** conviene usar un *Merchant of Record* (Lemon Squeezy, Paddle) para productos digitales. Ellos cobran, liquidan el IVA/sales tax de cada país y te pagan a ti. Evita registrarte para IVA en decenas de jurisdicciones. Stripe directo es posible pero te deja el IVA (en la UE, régimen OSS) a ti.
- **Gestor/asesor:** el sistema prepara ingresos, gastos y facturas; la contabilidad oficial y la presentación de impuestos las hace tu gestoría. El Financial Agent exporta datos, no declara.
- **RGPD:** cualquier venta o captación de emails en la UE lo activa. Hace falta política de privacidad, base legal, y registro de tratamientos. Los datos de clientes se guardan mínimos y por negocio.
- **Reglamento de IA de la UE:** exige transparencia en cierto contenido generado por IA. Cada plataforma además tiene su propia política de declaración.
- **Cuentas en plataformas:** se crean a nombre de la SL. La verificación de identidad (KYC) la haces tú.
- **Idiomas:** el sistema trabaja multi-idioma desde el modelo de datos (`locale` en productos y negocios). Primer mercado propuesto: inglés (mayor volumen y menos competencia relativa en nichos de nicho que en español). El español queda como segundo.

---

## 2. Presupuesto de IA: política propuesta

Objetivo de la Fase 1-2: **20-40 €/mes** con tope duro.

| Palanca | Decisión |
|---|---|
| Tope global | `monthly_cap_eur = 30` (editable). Al 80% alerta, al 100% el router bloquea llamadas de pago y solo permite modelos locales/gratuitos |
| Triaje y volumen | Modelos gratuitos o locales (Ollama en el Mac, tiers gratuitos de proveedores) |
| Planificación, código, decisiones | Un modelo de pago de gama alta, pero con límite de tokens por tarea |
| Caché | Por `content_hash` y por prompt+contexto idéntico |
| Reinversión | Regla configurable: el tope sube un % de los ingresos netos reales de los negocios. Nunca de los previstos |

---

## 3. Cuentas y claves: qué necesito y cómo averiguarlo

No sabes qué tienes, así que lo resolvemos con un inventario. Yo no voy a buscar credenciales en tu Mac. Tú me dices cuáles tienes y las pones tú en un archivo `.env` local que no se sube a ningún repositorio.

### Imprescindible para la Fase 1 (todas gratuitas)
| Cuenta | Para qué | Coste |
|---|---|---|
| Un proveedor de modelos con API (Google AI Studio/Gemini, OpenRouter, Groq u otro) | Cerebro de los agentes | Hay tier gratuito |
| Un proveedor de pago opcional (Anthropic, OpenAI u otro) | Planificación y código | Pago por uso, con tope |
| GitHub | Control de versiones, fuente de datos | Gratis |
| Docker Desktop | Sandbox y servicios | Gratis |
| Ollama (local) | Modelos locales | Gratis |

### Para la Fase 2
Reddit (app API), Product Hunt (token de desarrollador), YouTube Data API (clave de Google Cloud), cuenta de Cloudflare (hosting gratuito de landings, dominio).

### Para la Fase 3
Dominio, Lemon Squeezy o Paddle (o Stripe), email transaccional (Resend/Brevo), Etsy/Shopify solo si se elige ese vertical.

**Pregunta para ti:** de esta lista, ¿cuáles tienes ya? Si ninguna, empezamos con una clave gratuita de Google AI Studio y GitHub, y con eso basta para arrancar.

---

## 4. Fase 0: cimientos (entregables)

1. Repositorio con estructura:
```
/apps/api          FastAPI: orquestador, políticas, router
/apps/web          Next.js: dashboard
/packages/agents   manifiestos YAML y prompts versionados
/packages/tools    herramientas registradas (+ manifiestos)
/packages/connectors  conectores de fuentes (Fase 2)
/infra             docker-compose, scripts de backup
/docs
```
2. `docker-compose.yml`: Postgres+pgvector, LiteLLM, Langfuse, API, web.
3. Migraciones de BD (Alembic).
4. Convenciones: tipado estricto, tests con pytest, pre-commit con escaneo de secretos, CI en GitHub Actions.
5. `.env.example` sin valores reales; `.gitignore` que excluye `.env`.

---

## 5. Fase 1: esquema SQL (núcleo)

Borrador de las tablas centrales. Se refinará al implementar.

```sql
-- Agentes y versiones de manifiesto
CREATE TABLE agents (
  id            text PRIMARY KEY,                -- 'ceo', 'research.generic'
  department    text NOT NULL,
  enabled       boolean NOT NULL DEFAULT true,
  current_version int NOT NULL DEFAULT 1
);
CREATE TABLE agent_versions (
  agent_id   text REFERENCES agents(id),
  version    int,
  manifest   jsonb NOT NULL,                     -- permisos, herramientas, límites, modelo
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (agent_id, version)
);

-- Objetivos y tareas
CREATE TABLE goals (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  business_id  uuid,                             -- null = a nivel de ecosistema
  origin       text NOT NULL,                    -- 'user' | 'ceo' | 'scheduler'
  statement    text NOT NULL,
  success_criteria jsonb NOT NULL DEFAULT '{}',
  budget_eur   numeric(10,2) NOT NULL DEFAULT 0,
  status       text NOT NULL DEFAULT 'active',   -- active|done|failed|cancelled
  created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE tasks (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  goal_id         uuid NOT NULL REFERENCES goals(id),
  parent_task_id  uuid REFERENCES tasks(id),
  type            text NOT NULL,                 -- 'research.web', 'write.report'...
  agent_id        text REFERENCES agents(id),
  input           jsonb NOT NULL,
  output          jsonb,
  status          text NOT NULL DEFAULT 'pending',
                  -- pending|ready|running|awaiting_approval|done|failed|cancelled
  idempotency_key text NOT NULL,
  lease_until     timestamptz,
  attempts        int NOT NULL DEFAULT 0,
  max_attempts    int NOT NULL DEFAULT 3,
  budget_eur      numeric(10,4) NOT NULL DEFAULT 0,
  created_at      timestamptz NOT NULL DEFAULT now(),
  UNIQUE (idempotency_key)
);
CREATE TABLE task_dependencies (
  task_id uuid REFERENCES tasks(id),
  depends_on uuid REFERENCES tasks(id),
  PRIMARY KEY (task_id, depends_on)
);

-- Event log y auditoría (solo se insertan filas)
CREATE TABLE events (
  id         bigserial PRIMARY KEY,
  ts         timestamptz NOT NULL DEFAULT now(),
  kind       text NOT NULL,                      -- 'task.started', 'tool.called'...
  actor      text NOT NULL,                      -- agente, 'user', 'system'
  business_id uuid, goal_id uuid, task_id uuid,
  payload    jsonb NOT NULL DEFAULT '{}'
);
CREATE TABLE audit_log (
  id         bigserial PRIMARY KEY,
  ts         timestamptz NOT NULL DEFAULT now(),
  actor      text NOT NULL,
  tool       text NOT NULL,
  action     text NOT NULL,
  decision   text NOT NULL,                      -- allowed|denied|needs_approval
  rule_id    uuid,
  input_redacted jsonb,
  output_redacted jsonb,
  prev_hash  text, hash text                     -- cadena de integridad
);

-- Políticas y aprobaciones
CREATE TABLE policy_rules (
  id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  priority  int NOT NULL,
  match     jsonb NOT NULL,                      -- agente, herramienta, acción, importe...
  effect    text NOT NULL,                       -- allow|require_approval|deny
  tier      text NOT NULL,                       -- autonomous|conditional|restricted
  enabled   boolean NOT NULL DEFAULT true
);
CREATE TABLE approvals (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  task_id    uuid REFERENCES tasks(id),
  requested_by text NOT NULL,
  action     jsonb NOT NULL,
  rationale  text NOT NULL,
  status     text NOT NULL DEFAULT 'pending',    -- pending|approved|rejected|expired
  decided_at timestamptz, decided_note text
);

-- Herramientas
CREATE TABLE tools (
  id text PRIMARY KEY, kind text NOT NULL,       -- builtin|mcp|forged
  current_version int NOT NULL DEFAULT 1
);
CREATE TABLE tool_versions (
  tool_id text REFERENCES tools(id), version int,
  manifest jsonb NOT NULL, code_hash text,
  trust_level int NOT NULL DEFAULT 0,            -- 0 borrador,1 sandbox,2 staging,3 producción
  test_report jsonb, created_by text,
  PRIMARY KEY (tool_id, version)
);
CREATE TABLE tool_grants (
  agent_id text REFERENCES agents(id), tool_id text REFERENCES tools(id),
  PRIMARY KEY (agent_id, tool_id)
);

-- Modelos y costes
CREATE TABLE llm_calls (
  id bigserial PRIMARY KEY, ts timestamptz NOT NULL DEFAULT now(),
  task_id uuid, agent_id text, provider text, model text,
  tokens_in int, tokens_out int, cost_eur numeric(10,6), latency_ms int
);
CREATE TABLE ledger_entries (                    -- coste/ingreso real imputado
  id bigserial PRIMARY KEY, ts timestamptz NOT NULL DEFAULT now(),
  business_id uuid, goal_id uuid, agent_id text,
  kind text NOT NULL,                            -- cost_llm|cost_tool|revenue|fee|refund
  amount_eur numeric(12,4) NOT NULL,             -- signo: ingresos +, costes -
  source text NOT NULL, verified boolean NOT NULL DEFAULT false
);
CREATE TABLE budgets (
  scope text NOT NULL, scope_id text NOT NULL,   -- global|business|agent|goal
  period text NOT NULL, cap_eur numeric(10,2) NOT NULL,
  PRIMARY KEY (scope, scope_id, period)
);

-- Memoria y artefactos
CREATE TABLE artifacts (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  task_id uuid, kind text, title text, uri text, content_hash text,
  version int NOT NULL DEFAULT 1, created_by text, created_at timestamptz DEFAULT now()
);
CREATE TABLE memories (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  scope text NOT NULL, scope_id text,            -- global|business|agent
  content text NOT NULL, embedding vector(768),
  provenance jsonb NOT NULL, confidence text NOT NULL,  -- verified|estimate|hypothesis
  expires_at timestamptz
);
```

Notas de diseño:
- `ledger_entries.verified` separa ingresos confirmados por una pasarela de ingresos estimados. El P&L por defecto solo suma `verified = true`.
- Los índices se definen al implementar (tareas por estado y lease, eventos por tiempo, memorias por vector).
- Los datos de Fase 2 (fuentes, señales, oportunidades) ya están descritos en `ARQUITECTURA.md` §5.

---

## 6. Manifiestos de los tres primeros agentes

```yaml
id: ceo
department: central
rol: >
  Convierte directrices del usuario en objetivos con criterios de éxito y presupuesto,
  descompone en tareas, asigna agentes, revisa resultados y propone decisiones.
modelo: {tarea: planificacion, tier: alto, fallback: [medio]}
herramientas: [tasks.create, tasks.read, memory.read, memory.write, approvals.request, report.write]
permisos:
  autonomas: [crear_tareas, leer_memoria, escribir_informes]
  condicionadas: []
  restringidas: [gastar_dinero, firmar, publicar]   # solo vía approvals.request
limites: {max_pasos: 20, max_tareas_por_ciclo: 10, eur_dia: 1.00}
salida: schema/plan_v1.json
```

```yaml
id: research.generic
department: market_intelligence
rol: "Investiga un tema con fuentes públicas y entrega un informe con evidencias citadas"
modelo: {tarea: investigacion, tier: barato, fallback: [local, medio]}
herramientas: [web.search, web.fetch, memory.read, memory.write, report.write]
permisos:
  autonomas: [leer_web_publica, escribir_informes]
  condicionadas: []
  restringidas: []
red: {dominios: ["*"], metodos: [GET]}   # solo lectura
limites: {max_pasos: 25, eur_dia: 0.75}
reglas: ["Toda afirmación factual lleva URL de origen", "Marcar cada dato como verified|estimate|hypothesis"]
salida: schema/report_v1.json
```

```yaml
id: developer.basic
department: innovation_lab
rol: "Escribe y prueba código dentro del sandbox. No despliega ni accede a credenciales"
modelo: {tarea: codigo, tier: alto, fallback: [medio]}
herramientas: [sandbox.run, sandbox.fs, git.local, tests.run]
permisos:
  autonomas: [escribir_codigo, ejecutar_en_sandbox]
  condicionadas: [desplegar]
  restringidas: [usar_credenciales_reales]
sandbox: {red: none, cpu: 1, ram_mb: 1024, timeout_s: 120}
limites: {max_pasos: 30, eur_dia: 1.50}
```

---

## 7. Contrato de herramienta

```yaml
id: web.fetch
version: 1
descripcion: "Descarga una URL y devuelve texto limpio"
entrada: {url: string}
salida: {status: int, text: string, content_hash: string}
efectos: lectura                 # lectura | escritura_local | escritura_externa | financiero
permisos_requeridos: [red:GET]
red_permitida: ["*"]
secretos: []
limite_frecuencia: {por_minuto: 30}
datos_no_confiables: true        # la salida se etiqueta como dato, nunca como instrucción
coste_estimado_eur: 0
```

El Policy Engine usa `efectos` para decidir: `lectura` suele ser autónoma; `escritura_externa` pasa a condicionada; `financiero` es restringida.

---

## 8. Dashboard de la Fase 1: wireframes

Estilo: oscuro, minimalista, tipografía monoespaciada para datos, un solo color de acento, mucho espacio en blanco.

```
┌───────────────────────────────────────────────────────────────────────────────────┐
│ ● ABE            [ Overview ] Agents  Tasks  Approvals(2)  Costs  Memory  Audit     │
├───────────────────────────────────────────────────────────────────────────────────┤
│  Coste mes   Presupuesto   Tareas hoy   Pendientes   Aprobaciones   Alertas        │
│  12,40 €     30 €  41%     87           14           2             1             │
├────────────────────────────────────────────┬──────────────────────────────────────┤
│ ACTIVIDAD EN VIVO                           │ AGENTES                              │
│ 14:02 research.generic  fetch  hn.com/...   │ ceo               ● idle            │
│ 14:02 research.generic  report borrador     │ research.generic  ● running 2 tareas│
│ 14:01 ceo               plan creado (6)     │ developer.basic   ○ pausado         │
│ 14:00 policy            denegado: publish   │          [Pausar] [Reanudar]         │
├────────────────────────────────────────────┴──────────────────────────────────────┤
│ CHAT CON CEO >  _                                                                  │
└───────────────────────────────────────────────────────────────────────────────────┘
```

Pantallas Fase 1:
1. **Overview:** KPIs, actividad en vivo (SSE), estado de agentes, chat.
2. **Tasks:** lista y grafo de dependencias de un objetivo; clic abre la traza completa.
3. **Approvals:** cola con la acción propuesta, justificación y botones Aprobar/Rechazar/Editar.
4. **Costs:** gasto por agente, modelo y objetivo; tope y proyección.
5. **Memory:** memorias con procedencia y confianza; borrado manual.
6. **Audit:** registro filtrable de acciones y decisiones.
7. **Controles de emergencia:** pausar agente, pausar todo (botón global siempre visible).

Las secciones GLOBAL INTELLIGENCE y Portfolio llegan en las Fases 2 y 4.

---

## 9. Plan de trabajo de la Fase 1 (hitos)

| Hito | Contenido | Verificación |
|---|---|---|
| 1.1 | Repo, Compose, migraciones, CI | `docker compose up` levanta todo; tests básicos verdes |
| 1.2 | Router de modelos + registro de coste + tope duro | Una llamada queda registrada con coste; superado el tope, se bloquea |
| 1.3 | Orquestador: objetivos, tareas, leases, idempotencia | Matar el proceso a mitad de tarea y que se recupere; duplicado rechazado |
| 1.4 | Policy Engine + aprobaciones + kill switches | Acción condicionada espera aprobación; pausa detiene al agente |
| 1.5 | Agent runtime + CEO + Researcher | Objetivo en lenguaje natural produce informe con fuentes |
| 1.6 | Sandbox + Developer básico | Código ejecutado sin red ni acceso al host; intento de salida bloqueado |
| 1.7 | Dashboard (Overview, Tasks, Approvals, Costs, Audit) | Actividad visible en vivo |
| 1.8 | Pruebas de inyección de instrucciones y backup/restauración | Web maliciosa de prueba no altera permisos; restauración probada |

---

## 10. Riesgos de la Fase 1 y mitigación

| Riesgo | Mitigación |
|---|---|
| Gasto descontrolado en modelos | Tope duro en el router; límites por tarea y por agente desde el hito 1.2 |
| Bucles infinitos de agentes | `max_pasos`, detección de repetición, timeouts en el orquestador |
| Inyección de instrucciones en la web | Contenido etiquetado como dato; el agente investigador no tiene herramientas de escritura |
| Alcance excesivo | Solo tres agentes y un tipo de tarea hasta cumplir los criterios de salida |
| Dependencia de un solo proveedor | LiteLLM con al menos dos proveedores configurados |
