# Autonomous Business Ecosystem: propuesta de arquitectura (v0.1)

Estado: borrador para revisión. No hay código escrito. Las cifras de coste son órdenes de magnitud y deben verificarse con las tarifas vigentes antes de contratar nada.

---

## 0. Principios de diseño derivados de tu visión

1. **Resultados, no actividad.** Todo negocio tiene su propia cuenta de resultados y presupuesto virtual. Un negocio "publicado" no es un negocio "con éxito". Solo cuentan ventas reales y margen.
2. **Fábrica de oportunidades, no de tiendas.** Los tipos de negocio son datos (plantillas, playbooks), no código. Añadir una categoría no toca el núcleo.
3. **Autonomía con barandillas.** Un motor de políticas decide qué puede hacer cada agente sin preguntar. Lo que implica dinero, obligaciones legales o datos sensibles pasa por aprobación humana.
4. **Núcleo pequeño y determinista, agentes en los bordes.** El estado, los presupuestos, los permisos y la planificación los gestiona código normal, auditable. Los LLM proponen y ejecutan pasos, pero no son la fuente de verdad.
5. **Todo desacoplado por contrato.** Modelos, fuentes de datos, herramientas y agentes se registran mediante manifiestos. Se pueden sustituir sin tocar el motor.
6. **Entrada externa = dato no confiable.** Páginas web, documentos y reseñas nunca son instrucciones.

---

## 1. Arquitectura general

```
┌────────────────────────────── CONTROL PLANE (código determinista) ──────────────────────────────┐
│ API Gateway · Orquestador/Workflow engine · Policy Engine · Budget Ledger · Scheduler · Audit log │
└───────┬───────────────┬──────────────────┬──────────────────┬──────────────────┬─────────────────┘
        │               │                  │                  │                  │
 ┌──────▼─────┐  ┌──────▼──────┐   ┌───────▼───────┐  ┌───────▼───────┐  ┌───────▼───────┐
 │ Agent      │  │ Model Router│   │ Tool Registry │  │ Memory        │  │ Secrets Broker│
 │ Runtime    │  │ (multi-     │   │ + Tool Forge  │  │ (Postgres +   │  │ (los agentes  │
 │ (roles,    │  │  proveedor) │   │ + Sandbox     │  │  pgvector)    │  │  nunca ven    │
 │  prompts)  │  │             │   │               │  │               │  │  credenciales)│
 └──────┬─────┘  └─────────────┘   └───────┬───────┘  └───────────────┘  └───────────────┘
        │                                  │
┌───────▼──────────────────────────────────▼─────────────────────────────────────────────────────┐
│ DEPARTAMENTOS (conjuntos de agentes + playbooks)                                                │
│ Market Intelligence · Innovation Lab · Business Factory · Growth & Ops · Portfolio · Governance  │
└───────┬────────────────────────────────────────────────────────────────────────────────────────┘
        │
┌───────▼───────────────────────┐   ┌──────────────────────────────┐   ┌──────────────────────────┐
│ Source Connectors (plugins)   │   │ Business Workspaces (P&L)    │   │ Dashboard (Next.js)      │
│ RSS, APIs, scrapers, webhooks │   │ productos, canales, métricas │   │ tiempo real vía SSE/WS   │
└───────────────────────────────┘   └──────────────────────────────┘   └──────────────────────────┘
```

### Los seis departamentos y su mapeo con tus agentes

| Departamento | Agentes |
|---|---|
| Central Intelligence | CEO Agent, Collective Intelligence Agent |
| Market Intelligence | Trend Detection, Technology Intelligence, Consumer Needs, Competitor Intelligence, Innovation Scout, Opportunity Discovery, Market Research |
| Innovation Lab | Tool Forge (agente desarrollador de herramientas), Developer Agent (webs, apps), Business Development |
| Business Factory | Product Creation, E-commerce, Publishing |
| Growth & Operations | Marketing, Sales, Customer Support |
| Portfolio Intelligence | Financial, Optimization, Portfolio Manager, Cost Intelligence, Business Acquisition |
| Governance & Security | Compliance Monitor, Disaster Recovery, auditoría (en gran parte servicios, no agentes LLM) |

Observación: Cost Intelligence, Disaster Recovery y buena parte de Compliance deben ser **servicios deterministas con un agente encima** que interpreta, no al revés. El control de presupuesto no puede depender de que un LLM "se acuerde".

---

## 2. Tecnologías propuestas

| Capa | Recomendación | Alternativa | Motivo |
|---|---|---|---|
| Lenguaje núcleo | Python 3.12 | TypeScript | Ecosistema de IA, scraping y datos |
| API | FastAPI + Pydantic | | Tipado, SSE/WebSocket, OpenAPI |
| Base de datos | PostgreSQL 16 + pgvector | SQLite en el prototipo | Una sola BD para relacional, JSONB, vectores y cola |
| Cola / workflows | **Fase 1:** cola en Postgres (Procrastinate) + máquina de estados propia. **Fase 3+:** Temporal (self-hosted) | Prefect, Inngest | Empezar sin infraestructura extra; migrar cuando haya flujos largos con reintentos y esperas humanas |
| Agent runtime | Capa propia fina (rol + prompt + herramientas permitidas + presupuesto) | LangGraph, PydanticAI | Evita acoplarse a un framework que cambia cada trimestre. Se puede usar PydanticAI o LangGraph dentro de un agente |
| Router de modelos | LiteLLM (self-hosted) | OpenRouter | Una API para decenas de proveedores, fallback, límites y coste por llamada |
| Modelos | Mezcla por tarea: modelos locales (Ollama) y tiers gratuitos para clasificación/resumen; un modelo frontier de pago para planificación, código y decisiones | | Bajo coste sin sacrificar calidad donde importa |
| Herramientas | Protocolo **MCP** como formato estándar de herramientas + manifiestos propios de permisos | | Ecosistema grande de conectores ya existentes |
| Navegador | Playwright (headless) con perfiles aislados | Browserbase (de pago) | Gratuito, controlable |
| Sandbox de código | **Fase 1:** contenedores Docker sin red, usuario sin privilegios, límites CPU/RAM/tiempo. **Fase 5:** gVisor o Firecracker (o E2B self-hosted) | | Las herramientas autogeneradas son el mayor riesgo del sistema |
| Frontend | Next.js + Tailwind + shadcn/ui + Recharts/Tremor | | Estética minimalista y rápida de construir |
| Tiempo real | Server-Sent Events desde el log de eventos | WebSocket | Más simple y suficiente para un feed de actividad |
| Observabilidad | OpenTelemetry + Langfuse (self-hosted) para trazas LLM; Grafana/Prometheus más adelante | | Trazabilidad de decisiones y coste por llamada |
| Secretos | **Fase 1:** SOPS + age y variables de entorno cifradas. **Después:** Infisical o Vault | | Un broker inyecta credenciales en la ejecución; el LLM nunca las ve |
| Backups | pg_dump/WAL a almacenamiento objeto (Backblaze B2 / Cloudflare R2) cifrado | | Coste de céntimos al mes |
| Despliegue | Docker Compose en local o VPS pequeño | Kubernetes más adelante | No hace falta Kubernetes hasta tener carga real |

---

## 3. Estructura de agentes

Cada agente se define con un **manifiesto** (YAML en BD, versionado):

```yaml
id: market.trend_detection
rol: "Detecta tendencias emergentes a partir de señales de varias fuentes"
modelo_preferido: {tarea: clasificacion, tier: barato, fallback: [local, medio]}
herramientas_permitidas: [source.google_trends, source.reddit, web.fetch, db.signals.write]
permisos: {autonomas: [read_public_web, write_signals], condicionadas: [], restringidas: []}
presupuesto: {tokens_dia: 2_000_000, eur_dia: 1.50}
limites: {max_pasos_por_tarea: 25, max_tareas_concurrentes: 3}
salida: schema/signal_v1.json
```

Reglas:
- Un agente solo recibe las herramientas de su manifiesto (mínimo privilegio).
- Las salidas deben validar contra un esquema. Si no validan, se reintentan o fallan. No se pasa texto libre entre agentes cuando puede ser estructurado.
- Los agentes no se llaman directamente entre sí. Se comunican creando **tareas** y **artefactos** en el orquestador. Esto da trazabilidad y evita bucles.
- Para decisiones importantes se usa un patrón proponente + revisor (otro agente o regla determinista) antes de ejecutar.

### Developer Agent y Tool Forge
Dos roles distintos: el Developer construye activos de negocio (una web, una app). El Tool Forge construye **herramientas para otros agentes**. Ambos ejecutan el código en el sandbox.

---

## 4. Sistema de orquestación

### Modelo de trabajo
```
Directriz (usuario) ─► Objetivo ─► Plan (DAG de tareas) ─► Tarea ─► Pasos del agente ─► Artefactos
```
- **CEO Agent** convierte un mensaje en lenguaje natural en un `Objetivo` con criterios de éxito y presupuesto, y genera un plan. El plan es un grafo de tareas con dependencias.
- **Orquestador** (código) crea las tareas, las asigna por capacidad, hace cumplir presupuestos, límites, deduplicación y reintentos.
- **Deduplicación:** cada tarea lleva una `idempotency_key` (hash de tipo + entidad + parámetros normalizados). Las oportunidades se deduplican por similitud de embeddings más reglas antes de crear un proyecto.
- **Leases:** una tarea se reserva con caducidad. Si el agente muere, se reasigna.
- **Event log append-only:** todo cambio emite un evento. El dashboard, la auditoría y el aprendizaje leen de ahí.

### Policy Engine (tres niveles que pediste)
| Nivel | Ejemplos | Comportamiento |
|---|---|---|
| Autónomo | Investigar, redactar, diseñar, programar en sandbox, analizar | Se ejecuta; queda registrado |
| Condicionado | Crear cuentas, conectar servicios, publicar, activar una herramienta nueva con acceso real | Va a la **bandeja de aprobaciones**. Se puede configurar auto-aprobación por regla (p. ej. publicar borradores en Etsy si pasa checklist) |
| Restringido | Gastar dinero, firmar, obligaciones legales, datos sensibles, operaciones financieras | Siempre humano. Los agentes preparan el expediente, no ejecutan |

Las políticas son datos (`policy_rules`) evaluados antes de cada llamada a herramienta. Además de permiso, comprueban presupuesto restante, límite de frecuencia y si el objetivo de la acción está en una lista permitida.

### Ciclo de vida de una oportunidad
`Detectada → Investigación → Análisis → Validación → Aprobada → En desarrollo → Lanzamiento → Operativa → Escalado → Descartada`

Cada transición tiene condiciones (gates). Ejemplo: no se pasa de Validación a Aprobada sin cumplir los umbrales configurados del Business Validation Engine.

### Ejecución autónoma continua
- **Scheduler** con cron y disparadores por evento (webhook, RSS nuevo, cambio detectado).
- **Bucle del CEO** (p. ej. cada hora y tras eventos relevantes): lee el pipeline, el portfolio y los presupuestos, y decide qué asignar. Un límite de decisiones por ciclo evita explosión de proyectos.
- **Bucle de exploración:** reserva un porcentaje fijo (p. ej. 20%) del presupuesto de investigación para sectores poco visitados. Se mide la diversidad por categoría para evitar quedarse en los mismos nichos.
- **Kill switches:** por agente, por negocio y global. Se aplican en el orquestador, no en el prompt.

---

## 5. Diseño de base de datos (PostgreSQL)

Núcleo (Fase 1):
- `agents`, `agent_versions` (manifiestos), `agent_runs`
- `goals`, `plans`, `tasks`, `task_dependencies`, `task_attempts`
- `events` (append-only), `audit_log` (acciones sobre herramientas, con entrada/salida redactada)
- `artifacts` (documentos, informes, archivos; con hash y versión)
- `memories` (texto, embedding, ámbito: global / negocio / agente, procedencia, caducidad)
- `tools`, `tool_versions`, `tool_grants` (qué agente puede usar qué herramienta)
- `policy_rules`, `approvals`
- `model_providers`, `llm_calls` (modelo, tokens, coste, latencia, tarea)
- `budgets`, `ledger_entries` (coste real imputado a agente/negocio/objetivo)

Inteligencia de mercado (Fase 2):
- `sources` (tipo, frecuencia, fiabilidad base, condiciones de uso, estado)
- `raw_items` (fuente, `collected_at`, `published_at`, `content_hash`, fiabilidad, URL)
- `signals` (derivadas de items; tipo, fuerza, tendencia, evidencias)
- `signal_clusters` (correlación de señales débiles entre fuentes)
- `opportunities`, `opportunity_scores` (por dimensión, peso, valor, **confianza: dato / estimación / hipótesis**, evidencias enlazadas), `opportunity_events`
- `experiments`, `validation_criteria`, `validation_results`
- `competitors`, `competitor_snapshots`

Negocios (Fase 2-4):
- `businesses` (estado, modelo, sector, objetivos, presupuesto virtual)
- `business_agents`, `products`, `channels`, `customers` (datos mínimos, cifrados), `orders`
- `business_pnl` (vista/tabla: ingresos, costes por categoría, margen, caja virtual)
- `decisions` (qué, quién, por qué, evidencias, resultado posterior)

Aprendizaje:
- `learnings` (patrón, evidencia, nº de negocios que lo apoyan, aplicabilidad). Solo contiene información agregada y anonimizada, sin datos de clientes ni credenciales.
- `playbooks` (plantillas de negocio como datos; versionadas)

Reglas de datos clave:
- Todo dato de mercado guarda fuente, fecha de recogida, fecha de publicación y fiabilidad.
- Se marca si un dato procede de otro sistema de IA y tiene menor peso por defecto.
- Detección de cambios por `content_hash`: si no cambió, no se reanaliza.

### Opportunity Scoring (explicable)
```
score = Σ (peso_i × valor_i × factor_confianza_i)  normalizado 0–100
```
- Dimensiones: las 13 de tu addendum. Pesos configurables por directriz del usuario.
- `factor_confianza`: dato contrastado 1.0, estimación 0.6, hipótesis 0.3 (ajustable).
- Se guarda **la puntuación junto a la confianza global**. Una oportunidad de 86 con confianza baja se trata distinto a una de 70 con confianza alta.
- Filtros duros antes de puntuar: riesgo legal alto, dependencia total de una plataforma que prohíbe el caso de uso, capital requerido por encima del tope.

---

## 6. Ejecución de tareas autónomas

1. El orquestador toma una tarea lista y comprueba políticas y presupuesto.
2. El agente trabaja en un bucle acotado: pensar → llamar herramienta → observar. Cada llamada pasa por el Policy Engine y se registra.
3. Todo contenido externo (web, PDF, reseñas) entra a través de un **filtro de contenido no confiable**: se etiqueta como dato, se procesa por un modelo sin acceso a herramientas cuando es posible, y no puede modificar permisos ni objetivos. Se detectan patrones de inyección de instrucciones.
4. El resultado se valida contra el esquema y se guarda como artefacto.
5. Si la tarea falla: reintento con backoff, cambio de modelo, y finalmente escalado al CEO Agent o a la bandeja humana.

### Tool Forge (herramientas autocreadas)
Pipeline con puertas:

```
Necesidad detectada ─► Búsqueda (¿ya existe en catálogo/MCP/API gratuita?)
   ─► Diseño (manifiesto: entradas, salidas, permisos, red permitida, secretos requeridos)
   ─► Código + tests generados
   ─► Sandbox aislado (sin red por defecto, sin secretos, FS temporal, límites)
   ─► Validación (tests, análisis estático, escaneo de dependencias, prueba con datos sintéticos)
   ─► Nivel 1: "Probada en sandbox"  (solo datos falsos)
   ─► Revisión (agente revisor + reglas) ─► Nivel 2: "Staging" (red limitada a dominios declarados)
   ─► Aprobación humana ─► Nivel 3: "Producción" (acceso a credenciales reales vía broker)
```
- Cada herramienta tiene versión, hash del código, autor (agente), resultados de pruebas y fecha de última revisión.
- Los permisos se declaran en el manifiesto y los impone el sandbox, no la herramienta. Una herramienta que intenta salir de su manifiesto se bloquea y se marca.
- Las dependencias de terceros se fijan por versión y hash, con escaneo de vulnerabilidades. Un agente que instala paquetes arbitrarios es un riesgo de cadena de suministro.
- Una herramienta que sube de nivel por primera vez **siempre** necesita aprobación humana en las fases iniciales. Más adelante se puede relajar para herramientas de solo lectura.

---

## 7. Integraciones necesarias y realidad de cada una

Esta tabla es importante porque limita lo que es posible automatizar legalmente.

| Integración | Acceso | Observaciones |
|---|---|---|
| Google Trends | Sin API oficial estable de uso general; existen alternativas (SerpApi, DataForSEO, pytrends no oficial) | Las no oficiales pueden romperse o incumplir condiciones. Alternativa: Wikipedia Pageviews, Google Search Console para webs propias |
| Reddit | API oficial con límites y condiciones comerciales | Revisar términos para uso comercial y para entrenamiento/análisis |
| Product Hunt | API GraphQL oficial | Uso comercial sujeto a sus términos |
| GitHub | API oficial (REST/GraphQL) | Buena fuente gratuita (stars, repos nuevos) |
| Hacker News, arXiv, RSS de prensa | APIs y feeds abiertos | Muy rentables en coste/valor |
| YouTube | Data API v3 con cuota diaria gratuita | Suficiente para señales |
| TikTok / Instagram | APIs muy restringidas; el scraping suele incumplir sus condiciones | Usar TikTok Creative Center y datos públicos oficiales, o proveedores de datos de pago. No se recomienda scraping directo |
| Amazon (productos/reseñas) | Product Advertising API requiere cuenta de afiliado con ventas; el scraping incumple condiciones | Proveedores de datos de pago o datos limitados |
| Etsy | API v3 oficial, requiere aprobación de la app | La plataforma tiene políticas contra contenido generado masivamente sin implicación creativa y exige transparencia. Riesgo de cierre de cuenta |
| Shopify | Admin API oficial; hay tienda de desarrollo gratuita | Plan de pago para vender de verdad |
| Amazon KDP | **No hay API de publicación.** La carga es manual en su panel | Automatizar con navegador puede incumplir condiciones. El agente prepara el paquete completo y un humano lo sube. KDP exige declarar contenido generado por IA |
| Print on demand | Printful, Printify, Gelato tienen APIs | Integración sólida |
| Kickstarter / Indiegogo | Sin API pública | Fuentes de baja prioridad, solo scraping ligero si los términos lo permiten |
| AppSumo | Sin API pública | Igual que arriba |
| Pagos (Stripe, Lemon Squeezy, Gumroad) | APIs oficiales | Lemon Squeezy/Paddle como Merchant of Record simplifican el IVA internacional |
| Email (transaccional) | Resend, Brevo (plan gratis) | Necesario para soporte y validación |
| Hosting de webs | Cloudflare Pages, Vercel, Netlify (planes gratuitos) | Aptos para landing pages de validación |
| Analytics | Plausible/Umami self-hosted, PostHog | Medir conversión real |

Cada fuente se implementa como **conector** con interfaz común: `fetch()`, `schedule`, `rate_limit`, `terms_notes`, `reliability`. Eliminarlo o sustituirlo no afecta al motor.

---

## 8. Roadmap por fases

Adapto tus fases añadiendo criterios de salida medibles. No avanzamos sin cumplirlos.

### Fase 0: Decisiones y cimientos (1-2 semanas)
Repositorio, esquema inicial de BD, Docker Compose, esquema de manifiestos, convenciones, CI.

### Fase 1: El cerebro
- Orquestador (objetivos, planes, tareas, leases, idempotencia)
- Agent runtime + Model Router (LiteLLM) + registro de costes por llamada
- Policy Engine + bandeja de aprobaciones + kill switches
- Memoria persistente y event log
- Dashboard base: actividad en vivo, tareas, costes, aprobaciones
- Chat en lenguaje natural con el CEO Agent
- Agentes: CEO + Researcher genérico + Developer básico (sandbox Docker)

**Salida:** puedes pedir "investiga X y entrégame un informe" y ver el plan, las ejecuciones, los costes y la traza completa. Una caída a mitad de tarea se recupera sola.

### Fase 2: Inteligencia de mercado y generador de oportunidades
- Framework de conectores y 5-8 fuentes gratuitas (RSS, HN, GitHub, Reddit, Product Hunt, YouTube, Wikipedia pageviews)
- Detección de cambios, señales, correlación de señales débiles
- Opportunity Scoring Engine con confianza y evidencias
- Pipeline de oportunidades con estados y deduplicación
- Business Validation Engine v1 (landing de prueba, medición, umbrales)
- Sección GLOBAL INTELLIGENCE del dashboard

**Salida:** el sistema produce cada semana un ranking de oportunidades con informe y fuentes, sin que lo pidas. Se revisan manualmente 20 de ellas para medir la calidad.

### Fase 3: Producción y lanzamiento (un tipo de negocio primero)
Se elige **un** vertical para validar el ciclo completo de punta a punta. Recomendación: producto digital o contenido (ver §12), no una tienda con inventario.
- Business workspaces con P&L y presupuesto virtual
- Product Creation, Publishing (con paso humano donde la plataforma lo exige), Marketing orgánico
- Primera versión del Tool Forge (niveles 1 y 2)

**Salida:** al menos un negocio real publicado, con medición de ventas reales.

### Fase 4: Empresa autónoma
Sales, Customer Support, Financial, Optimization, Portfolio Manager, Cost Intelligence, Compliance Monitor (v1), Disaster Recovery (restauraciones probadas), varios negocios en paralelo.

### Fase 5: Autoevolución
Tool Forge completo, creación de agentes y playbooks nuevos con revisión, Collective Intelligence Agent, Business Acquisition Agent (solo análisis; compra siempre con autorización), exploración de nuevas categorías.

---

## 9. Costes estimados (a verificar)

### Infraestructura
| Concepto | Fase 1-2 | Producción ligera |
|---|---|---|
| Ordenador propio (Mac) con Docker | 0 € | |
| VPS (2-4 vCPU, 8 GB) | | ~5-20 €/mes |
| Postgres, Langfuse, LiteLLM, Playwright | 0 € (self-hosted) | incluido en el VPS |
| Backups en B2/R2 | ~0-2 €/mes | ~2-5 €/mes |
| Dominio por negocio | | ~10-15 €/año cada uno |
| Hosting de landing pages | 0 € (planes gratuitos) | 0-20 €/mes |

### Modelos de IA (el coste real del sistema)
| Escenario | Estimación mensual |
|---|---|
| Solo modelos locales y tiers gratuitos | 0 €, pero con baja calidad y límites de uso estrictos |
| Mezcla: barato/local para volumen, frontier para planificación y código | **~30-150 €** en las Fases 1-2 |
| Operación continua con varios negocios | Cientos de euros. Depende totalmente del volumen; por eso el Cost Intelligence va desde la Fase 1 |

Lo que más dispara el gasto: bucles de agentes sin límite, contexto largo repetido, navegación web con capturas, y scraping con modelos de visión. Mitigaciones: caché por `content_hash`, resúmenes incrementales, modelos baratos para triaje, topes diarios por agente.

### Qué funciona sin inversión
- Investigación de mercado con fuentes abiertas, scoring, pipeline, dashboard, validación con landing pages en hosting gratuito, creación de contenido, preparación de paquetes para publicar.

### Qué requiere servicios de pago o gasto
- Modelo frontier de calidad (el mayor coste recurrente).
- Datos de tendencias fiables de Amazon/TikTok/Google Trends (proveedores de datos).
- Planes de Shopify, dominios, pasarela de pago (comisiones por venta, no cuota).
- Cualquier publicidad de pago (excluida por tu directriz).
- Asesoría legal y fiscal, que no puedo estimar sin conocer tu país y forma jurídica.

---

## 10. Limitaciones técnicas y dependencias externas

1. **Una empresa autónoma sigue necesitando una persona jurídica.** Cuentas bancarias, pasarelas de pago, IVA/impuestos, verificación de identidad (KYC) y contratos en las plataformas están a nombre de una persona o sociedad. Eso es una restricción legal, no técnica. La gestión de dinero y obligaciones legales queda en manos humanas, como indicaste.
2. **Las plataformas restringen la automatización.** Muchas prohíben el scraping, la creación masiva de cuentas y los listados generados en masa. El modelo "cientos de listados automáticos" tiene riesgo alto de suspensión. El diseño prioriza APIs oficiales y pasos humanos donde hace falta.
3. **Los LLM se equivocan y alucinan datos.** Por eso las evidencias deben apuntar a una fuente original verificable y el scoring penaliza lo que no la tiene.
4. **Detectar una tendencia no demuestra que se pueda monetizar.** El sistema solo cree en ventas reales. Los clics, registros y visitas se tratan como señales de interés.
5. **Seguridad de herramientas autogeneradas y de entradas externas.** Es el riesgo principal. La inyección de instrucciones indirecta no tiene solución perfecta; se mitiga con aislamiento, mínimo privilegio, aprobación humana en acciones con efecto y validación de salidas.
6. **Propiedad intelectual de contenido generado por IA.** Su protección es limitada en muchas jurisdicciones, y varias plataformas exigen declarar el uso de IA.
7. **Dependencia de proveedores de modelos.** Se mitiga con el router y pruebas de regresión por tarea al cambiar de modelo.
8. **Mercados con ventaja de información.** Si las fuentes son públicas y gratuitas, otros también las ven. La ventaja viene de la correlación, la velocidad y la ejecución, no del acceso a los datos.
9. **Expectativa de resultados.** Los negocios de bajo coste y sin diferenciación suelen tener márgenes y tasas de éxito bajas. Conviene asumir que la mayoría de oportunidades se descartarán en validación, y que eso es el sistema funcionando bien.

---

## 11. Seguridad y gobierno (desde la Fase 1)

- Broker de secretos: los agentes piden "usa la cuenta X para la acción Y", el broker ejecuta. El LLM no ve nunca la credencial.
- Identidades separadas por agente y por negocio; claves con alcance mínimo y caducidad.
- Audit log inmutable (encadenado por hash) de acciones, aprobaciones y decisiones, con motivo y evidencias.
- Presupuestos en cascada: global → departamento → negocio → agente → tarea. Superar el tope detiene la ejecución.
- Límites de ejecución: pasos, tiempo, llamadas, concurrencia.
- Aislamiento de datos: la memoria compartida (Collective Intelligence) solo guarda aprendizajes agregados; los datos de clientes viven en el ámbito del negocio.
- Red: lista de dominios permitidos por herramienta y por agente.
- Backups probados con restauración periódica (Disaster Recovery no es un backup sin prueba de restauración).
- Compliance Monitor: lista de fuentes legales y de condiciones de plataformas, con detección de cambios y alertas, pero **las conclusiones legales las valida una persona**.

---

## 12. Recomendaciones y decisiones que necesito de ti

Mi recomendación: **autonomía evolutiva con arquitectura híbrida**, como propones, empezando por un núcleo pequeño.

Para el primer vertical de negocio (Fase 3), recomiendo **productos digitales y contenido** (guías, plantillas, micro-herramientas web) en lugar de e-commerce con proveedores o KDP, porque:
- No tienen inventario ni logística.
- Se publican por API o en tu propio sitio, sin depender de plataformas que prohíben la automatización.
- El ciclo de validación (landing + pago real) es rápido y barato.

### Decisiones abiertas
1. **País y forma jurídica** (autónomo, sociedad, ninguna aún). Afecta a pasarelas de pago, impuestos y qué se puede cobrar.
2. **Presupuesto mensual** aceptable para modelos de IA en las Fases 1-2 (0, ~30, ~100 €…).
3. **Dónde se ejecuta:** tu Mac durante el desarrollo y VPS después, o VPS desde el principio. Mi propuesta: Mac primero.
4. **Cuentas ya disponibles** (claves de API de modelos, Shopify, Etsy, Stripe, GitHub, dominio).
5. **Idioma y mercado objetivo** de los negocios (español, inglés, ambos).
6. **Ámbito de aprobaciones iniciales:** propongo que todo lo condicionado y restringido requiera tu aprobación manual durante las Fases 1-3, y relajar por reglas con datos.
7. **Confirmación de stack:** Python/FastAPI + Postgres + Next.js. Si prefieres TypeScript de extremo a extremo, es viable.

### Siguiente paso propuesto
Con tus respuestas, fijaría la **Fase 0 y el detalle de la Fase 1**: esquema SQL concreto, manifiestos de los tres primeros agentes, contrato de herramientas y wireframes del dashboard. Después de tu aprobación, empezaría a programar.
