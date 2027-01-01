# Multiusuario: qué está hecho y qué falta

## Hecho
- **Propietarios** (`owners`): el fundador es `admin`; el resto, `member`, con % de comisión configurable.
- **Aislamiento en Postgres (Row-Level Security).** Las peticiones de usuario y los agentes que trabajan
  para un usuario usan el rol `abe_app`; cada consulta solo ve y escribe filas de su propietario. El
  propietario de cada fila lo fija un disparador desde su origen (tarea, objetivo, negocio...), así que
  no se puede escribir en nombre de otro. Tests: `tests/test_isolation.py`.
- **Datos compartidos de solo lectura:** fuentes, items y señales de mercado (públicos), agentes y herramientas.
- **Auditoría:** los miembros pueden escribir pero no leer; solo el administrador la consulta.
- **Sesiones:** contraseñas con scrypt, token aleatorio (solo se guarda su hash), cookie `httpOnly` y
  `SameSite=Lax`, 14 días, límite de 5 intentos fallidos cada 15 minutos, el cambio de contraseña cierra
  las sesiones. Tests: `tests/test_auth.py`.
- **Acciones solo de administrador:** pausar/reanudar el sistema, activar agentes, auditoría, estrategia
  y política de reinversión.
- **Publicación:** cada propietario publica en su propio proyecto de Cloudflare Pages.

## Pendiente antes de abrir a otros usuarios
1. **Stripe Connect:** hoy los cobros van a la cuenta del fundador, así que a los miembros se les bloquea
   crear enlaces de pago. Con Connect cada usuario cobra en su cuenta y la comisión se descuenta sola.
2. **Estrategia, presupuesto y descubrimiento por usuario:** hoy son globales (los fija el fundador) y el
   descubrimiento diario crea oportunidades solo para el fundador.
3. **Registro e invitaciones:** hoy los usuarios se crean por Terminal (`python -m app.users_cli create`).
4. **Rol de base de datos separado en producción:** hoy la API cambia al rol limitado con `SET ROLE`; en el
   servidor conviene que la API se conecte directamente con un usuario sin privilegios.
5. **Privacidad y condiciones:** el administrador puede ver los datos de todos los usuarios (necesario para
   operar y cobrar comisiones), así que hay que decirlo en las condiciones y el aviso de privacidad.
