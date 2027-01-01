# Tareas que solo puedes hacer tú

Marca con [x] lo que vayas completando. Orden por prioridad. Nunca pegues claves en el chat:
escríbelas tú en el archivo indicado.

## Ahora (desbloquea el trabajo con modelos buenos)

- [ ] **1. Gestor de contraseñas con 2FA.** Dónde: https://bitwarden.com (gratis). Guarda ahí todo lo demás.
- [x] **2. Clave de Google Gemini (API gratuita).** Dónde: https://aistudio.google.com/apikey con alvarostrategy@gmail.com.
      Qué hacer: pegar en `/Users/alvaromola/Autonomous Business Hub /.env` la línea `GEMINI_API_KEY=tu_clave`.
- [x] **3. (Opcional) Clave de OpenRouter** para rutas `:free`. Dónde: https://openrouter.ai/keys.
      En `.env`: `OPENROUTER_API_KEY=...`. No cargues saldo de pago todavía.
- [ ] **4. (Opcional) Clave de Groq.** Dónde: https://console.groq.com/keys. En `.env`: `GROQ_API_KEY=...`.
- [ ] **5. Mirar el dashboard** (yo ya lo revisé con un navegador automático y corregí detalles). Dónde: Terminal, `cd "/Users/alvaromola/Autonomous Business Hub " && scripts/dev.sh start`
      y abrir http://127.0.0.1:3000. Dime qué cambiarías (diseño, textos, pantallas).

## Ahora: crear tu contraseña del panel (el panel ya exige iniciar sesión)

- [ ] **P1.** En la Terminal (te pide la contraseña dos veces sin mostrarla; mínimo 12 caracteres):
      `cd "/Users/alvaromola/Autonomous Business Hub /apps/api" && uv run python -m app.users_cli set-password alvarostrategy@gmail.com`
      Después entra en http://127.0.0.1:3000 con tu email y esa contraseña. Guárdala en Bitwarden.

## Urgente: rotar claves que se pegaron en el chat

Las claves de Gemini, OpenRouter y OpenAI se pegaron en la conversación y se consideran expuestas.
- [ ] **R1. OpenAI** (es de pago, la más importante): https://platform.openai.com/api-keys → borra la clave
      actual y crea otra. Después pon un **límite de gasto** en
      https://platform.openai.com/settings/organization/limits (por ejemplo 10 €/mes).
- [ ] **R2. Gemini**: https://aistudio.google.com/apikey → crea una nueva y borra la anterior.
- [ ] **R3. OpenRouter**: https://openrouter.ai/keys → crea una nueva y borra la anterior.
- Guarda las nuevas con el comando silencioso de la Terminal (no por el chat):
  `read -s "k?Clave: " && echo && sed -i '' "s|^NOMBRE_DE_LA_VARIABLE=.*|NOMBRE_DE_LA_VARIABLE=$k|" .env && unset k`

## Pronto (Fase 2, inteligencia de mercado)

- [x] **6. Cuenta de GitHub** con el mismo Gmail, y un repositorio **privado** para el proyecto.
      Dónde: https://github.com/new. Luego me das la URL y te indico cómo subir el código.
- [x] **7. (ANULADA) Reddit: app de API.** Reddit cerró el acceso nuevo a su API (31-oct-2026). Sustituido por Hacker News (Algolia) y Stack Exchange, que no necesitan cuenta. ~~Reddit: app de API~~ (script app, solo lectura). Dónde: https://www.reddit.com/prefs/apps.
      En `.env`: `REDDIT_CLIENT_ID=` y `REDDIT_CLIENT_SECRET=`. Lee antes los términos de uso de la API.
- [ ] **8. Product Hunt: token de desarrollador.** Dónde: https://www.producthunt.com/v2/oauth/applications.
      En `.env`: `PRODUCTHUNT_TOKEN=`.
- [ ] **9. YouTube Data API.** Dónde: https://console.cloud.google.com (proyecto nuevo, activar YouTube Data API v3).
      En `.env`: `YOUTUBE_API_KEY=`. Pon límite de cuota.
- [ ] **10. GitHub token personal** (solo lectura pública) para ampliar el límite de la API.
      Dónde: GitHub > Settings > Developer settings. En `.env`: `GITHUB_TOKEN=`.

## Antes del primer negocio real (Fase 3)

- [x] **11. Reunión con tu gestor/asesor.** (decidido: no hace falta) Guion preparado en `docs/BRIEFING_GESTOR.md`. Preguntas resumidas: Preguntas: IVA y OSS para ventas digitales a particulares de la UE
      y fuera de la UE; si conviene vender a través de un Merchant of Record (Lemon Squeezy, Paddle);
      si el objeto social de la SL cubre estas actividades; obligaciones RGPD; facturación electrónica.
- [ ] **12. Dominio** para la SL y email de operaciones (`ops@dominio`). Dónde: Cloudflare Registrar o similar (~10 €/año).
      Después: Cloudflare Email Routing (gratis) para reenviar a tu Gmail.
- [x] **13. Cuenta de cobros** (se usará Stripe, que ya tienes; ver tarea 20)
- (antes) **13. Cuenta de cobros** (Lemon Squeezy o Paddle) a nombre de la SL, según lo que diga el gestor.
      Requiere tu verificación de identidad. No la creo yo.
- [ ] **14. Confirmar el primer vertical.** Análisis en `docs/DECISIONES_NEGOCIO.md` (recomendado: plantillas/guías digitales).
- [ ] **15. Confirmar idioma/mercado inicial** (propuesto: inglés; razones en `docs/DECISIONES_NEGOCIO.md`).

## Hecho por mí (ya no tienes que hacerlo)
- Las variables de las claves (`GITHUB_TOKEN`, `YOUTUBE_API_KEY`, `REDDIT_*`, `PRODUCTHUNT_TOKEN`) ya están como
  líneas vacías en `.env`: solo pega el valor tras el `=`.
- Para comprobar qué claves funcionan sin enseñarlas: `python3 scripts/check_keys.py`.
- PATH de tu Terminal, revisión visual del dashboard, briefing del gestor y análisis de verticales.

## Para validar con ventas reales (necesario antes de publicar ninguna landing)

- [x] **16. Cuenta de Cloudflare** (pasos: registro en https://dash.cloudflare.com/sign-up, plan Free, 2FA en My Profile → Authentication) (gratis) con el Gmail del proyecto. Dónde: https://dash.cloudflare.com/sign-up.
      Sirve para alojar las landings (Pages) y recoger emails con una función propia. Cuando la tengas,
      creo el despliegue y te pido un token con permisos mínimos (solo Pages de un proyecto).
- [ ] **17. Enlace de pago real** (Lemon Squeezy o Paddle, ver tarea 13) para el primer producto de prueba.
      Sin enlace de pago la landing solo puede ser una lista de espera, y sin un endpoint de emails el
      formulario queda desactivado. Nada se publica sin tu aprobación.

## Cuando tengas Cloudflare y la cuenta de cobros (lo dejo preparado)

- [x] **18. Token de Cloudflare con permisos mínimos.** https://dash.cloudflare.com/profile/api-tokens →
      Create Token → Custom token → permiso **Account · Cloudflare Pages · Edit**, limitado a tu cuenta.
      Guárdalo con el comando silencioso en `CLOUDFLARE_API_TOKEN`. Tu Account ID está en la barra lateral
      derecha de la página principal del panel (`CLOUDFLARE_ACCOUNT_ID`, no es secreto).
- [ ] **19. Webhook de Lemon Squeezy.** Settings → Webhooks → añade la URL pública
      `https://<tu-dominio>/webhooks/lemonsqueezy`, eventos `order_created` y `order_refunded`, y un
      "signing secret" largo que guardas en `LEMONSQUEEZY_WEBHOOK_SECRET`. Para que la URL sea
      accesible desde Internet hace falta el VPS o un túnel (lo montamos juntos).
- Las ventas verificadas alimentan el libro de cuentas, el experimento y el tope de reinversión.

## Stripe (tareas 20 y 21)

- [ ] **20. Clave restringida de Stripe en MODO PRUEBAS** (empieza siempre en pruebas, sin dinero real).
      Dashboard de Stripe → activa "Modo de prueba/Test mode" → https://dashboard.stripe.com/test/apikeys →
      **Crear clave restringida** → permisos en **Escritura**: Products, Prices y Payment Links; **Lectura**: Events; el resto en
      "Ninguno". Guárdala con el comando silencioso en `STRIPE_API_KEY` (empieza por `rk_test_`).
- [ ] **21. Webhook de Stripe** (cuando haya URL pública): Developers → Webhooks → Add endpoint
      `https://<tu-dominio>/webhooks/stripe`, eventos `checkout.session.completed`,
      `checkout.session.async_payment_succeeded` y `charge.refunded`. El "signing secret" (`whsec_...`)
      va en `STRIPE_WEBHOOK_SECRET`. Para probar en local se puede usar la CLI de Stripe (`stripe listen`).
- Las landings con enlace de modo pruebas **nunca se publican**. Para vender de verdad: clave `rk_live_` y tu
  aprobación expresa.

## Gumroad

- [x] **G1.** Cuenta creada y método de cobro añadido.
- [ ] **G2.** Token: Settings → Advanced → Applications → crear "abe" (redirect `http://localhost`) →
      **Generate access token**. Guárdalo con el comando silencioso en `GUMROAD_ACCESS_TOKEN` y comprueba con
      `python3 scripts/check_keys.py`.

## Mantenimiento

- Tras reiniciar el Mac: `scripts/dev.sh start` (arranca Docker/Colima, Postgres, API, worker y web).
- Para modelos locales: `ollama serve` en otra terminal.
- Copia de seguridad: `scripts/backup.sh backup`.
