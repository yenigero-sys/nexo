# Nexo · Mensajería en tiempo real con agenda y recordatorios

Aplicación web que combina **chat directo y grupal** con una **agenda integrada**.
Cuando llega la hora configurada de una cita, el servidor emite un recordatorio
por **WebSocket** que aparece como aviso interno (toast), en la campana y en el
panel de notificaciones; si el usuario lo autoriza y la pestaña está en segundo
plano, también como **notificación del navegador**.

**Demo en vivo (Render):** <https://nexo-pkxq.onrender.com> — plan gratuito; si
la app estuvo ~15 minutos sin uso, la primera visita tarda medio minuto en
despertar el servicio y la base vuelve a los datos demo (ver
[Despliegue en Render](#despliegue-en-render)).

- **Backend:** FastAPI + WebSockets (`/ws`) + SQLite (biblioteca estándar).
- **Frontend:** HTML + CSS + JavaScript sin frameworks ni paso de build
  (`app/static/`), WebSocket nativo del navegador.
- **Fechas:** se guardan en UTC y se muestran en la zona horaria IANA del usuario
  (detectada por el navegador). En Windows `zoneinfo` necesita el paquete `tzdata`.

## Funcionalidad

- **Cuentas:** registro, inicio y cierre de sesión; cookie `HttpOnly` + `SameSite=Lax`;
  contraseñas con PBKDF2-HMAC-SHA256 (600 000 iteraciones); sesiones de 30 días.
- **Mensajería:** chats 1:1 y grupos, presencia en línea, «escribiendo…»,
  acuse de lectura (doble check; en grupos cuando todos los demás han leído),
  contador de no leídos, título de pestaña con el total pendiente, historial
  paginado, envío por REST o por WebSocket.
- **Agenda:** calendario mensual, citas del día seleccionado, crear / editar /
  eliminar, duración y ubicación, recordatorio configurable (al comenzar, 5, 15,
  30 min, 1 h, 2 h o el día anterior).
- **Recordatorios:** un scheduler en segundo plano revisa las citas pendientes
  cada `NEXO_REMINDER_POLL` segundos (5 s por defecto). Cada aviso se reclama con
  un `UPDATE ... WHERE reminder_handled_at IS NULL`, de modo que no se duplica
  aunque haya varias réplicas o polling solapado; si el servidor estuvo caído y
  la cita ya terminó, se marca como gestionada sin enviar un aviso extemporáneo.
- **Notificaciones:** campana con contador, panel con «Marcar todas», clic en un
  aviso para ir a la agenda de esa cita, y notificación del navegador (se activa
  desde el pie del panel).
- **Seguridad:** CSP estricta, `X-Frame-Options: DENY`, `nosniff`, validación del
  `Origin` en el WebSocket, validación de pertenencia a cada conversación,
  consultas SQL parametrizadas y límites de longitud en todos los campos.

## Arranque rápido (Windows)

```powershell
cd <ruta-del-proyecto>
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8010
```

Abrir <http://127.0.0.1:8010>. La base y los datos demo se crean solos en
`data/nexo.db` la primera vez.

**Cuentas demo** (contraseña `demo1234`):

| Cuenta | Correo |
| --- | --- |
| Ana Torres | `ana@nexo.app` |
| Luis Gómez | `luis@nexo.app` |
| Sofía Ramírez | `sofia@nexo.app` |

El botón **Probar demo** de la pantalla de acceso entra directamente como Ana.

## Despliegue en Render

El repositorio incluye `render.yaml` (Blueprint) listo para Render:

- Runtime Python, plan `free`, región `oregon`, rama `main`.
- Build: `pip install -r requirements.txt`.
- Start: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`.
- Health check: `/api/health`.
- `NEXO_COOKIE_SECURE=1` (la cookie de sesión solo viaja por HTTPS) y
  `NEXO_SEED_DEMO=1` (datos demo en una base vacía).

Servicio ya desplegado: <https://nexo-pkxq.onrender.com> (panel:
<https://dashboard.render.com/web/srv-dci8b5favr4c739dddhg>). Cada push a `main`
vuelve a desplegar automáticamente.

Para recrearlo desde cero en otra cuenta: **New → Blueprint**, conecta el
repositorio `yenigero-sys/nexo` y pulsa **Apply** (o crea el servicio web con
las mismas opciones de `render.yaml`).

**Limitaciones del plan gratuito:**

- El servicio se duerme tras unos 15 minutos sin tráfico; la primera visita
  después tarda aproximadamente medio minuto en despertarlo.
- El sistema de archivos es efímero: la base SQLite se recrea con los datos demo
  en cada despliegue, reinicio o despertar, así que los mensajes, cuentas y citas
  nuevos no se conservan.
- Para conservar los datos entre reinicios hay que usar un plan de pago
  (`plan: starter`), añadir un disco persistente montado en `/var/data` y definir
  `NEXO_DB_PATH=/var/data/nexo.db` (hay líneas comentadas en `render.yaml`).
- Debe ejecutarse un solo worker: la presencia y las conexiones WebSocket viven
  en la memoria del proceso.

## Configuración (variables de entorno)

| Variable | Por defecto | Descripción |
| --- | --- | --- |
| `NEXO_DB_PATH` | `data/nexo.db` | Ruta del archivo SQLite. |
| `NEXO_SEED_DEMO` | `1` | `0` desactiva las cuentas y datos de ejemplo. |
| `NEXO_REMINDER_POLL` | `5` | Segundos entre revisiones del scheduler (mín. 0,25). |
| `NEXO_COOKIE_SECURE` | `0` | Poner `1` cuando se sirva por HTTPS. |

## Estructura

```
app/
  main.py        FastAPI: REST, WebSocket /ws, estáticos y ciclo de vida
  auth.py        Sesiones por cookie y dependencias de autenticación
  security.py    PBKDF2 para contraseñas y hash de tokens de sesión
  db.py          Esquema SQLite y datos demo
  store.py       Consultas y operaciones de persistencia
  presenters.py  Serialización pública de usuarios, mensajes, citas y avisos
  schemas.py     Modelos Pydantic con mensajes de error en español
  realtime.py    ConnectionManager (conexiones por usuario, presencia, difusión)
  reminders.py   Scheduler que convierte citas próximas en notificaciones
  utils.py       Fechas ISO, zonas horarias y textos de recordatorio
  static/        index.html, styles.css, app.js, favicon.svg
data/            Bases SQLite (nexo.db demo, e2e.db de pruebas)
tests/           Pruebas automatizadas (ver abajo)
capturas/        Capturas de la verificación con Chrome real
```

## API y WebSocket (resumen)

REST (`/api`): `auth/config`, `auth/session`, `auth/register`, `auth/login`,
`auth/logout`, `auth/me` (GET/PATCH), `users`, `conversations` (GET/POST),
`conversations/{id}/messages` (GET/POST), `conversations/{id}/read`,
`appointments` (GET/POST/PATCH/DELETE), `notifications` (GET),
`notifications/{id}/read`, `notifications/read-all`, `health`.

WebSocket `/ws` (requiere cookie de sesión y mismo `Origin`): el cliente envía
`ping`, `typing`, `read` y `message.send`; el servidor emite `ready`, `presence`,
`typing`, `message.new`, `conversation.created`, `conversation.read`,
`notification.new`, `notification.read`, `notifications.read_all`, `pong` y `error`.

## Pruebas

Con el servidor demo de 8010 en marcha:

```powershell
.\.venv\Scripts\python.exe tests\ui_probe.py      # solo lectura + capturas 01–03
```

Pruebas de protocolo y E2E (usan un servidor aislado en 8011 con base limpia):

```powershell
# Terminal A (desde la raíz del proyecto, con data/e2e.db borrada antes):
$env:NEXO_DB_PATH='data/e2e.db'; $env:NEXO_REMINDER_POLL='1'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8011

# Terminal B:
.\.venv\Scripts\python.exe tests\ws_smoke.py      # 18 comprobaciones WS/API
.\.venv\Scripts\python.exe tests\e2e_ui.py        # 78 comprobaciones con Chrome real
```

Comprobación de solo lectura contra el despliegue público (no escribe mensajes
ni citas; usa los datos demo, así que la base debe estar recién reiniciada):

```powershell
$env:NEXO_URL='https://nexo-pkxq.onrender.com'
.\.venv\Scripts\python.exe tests\render_smoke.py   # 21 comprobaciones HTTPS/WSS
```

`tests/e2e_ui.py` usa Playwright con el Chrome instalado
(`C:\Program Files\Google\Chrome\Application\chrome.exe`, o `NEXO_CHROME`), inicia
sesión con Ana y Luis en contextos separados y cubre presencia, typing, mensajes
en tiempo real, no leídos, acuses de lectura, grupos, creación de cita con
recordatorio (toast, campana, panel y notificación del navegador), editar/eliminar
cita, registro, logout y vista móvil. Espera una base E2E recién creada (3
conversaciones sembradas). Si el directorio temporal del sistema no es escribible,
ejecutar antes `$env:TEMP = (Resolve-Path '.tmp').Path; $env:TMP = $env:TEMP`.

## Notas

- **Zona horaria:** sin `tzdata` en Windows, `ZoneInfo("America/Caracas")` falla y
  el servidor rechaza la zona del usuario (422) o cae a UTC en los recordatorios.
- **Notificación del navegador:** solo se muestra si el usuario concedió permiso
  (botón «Activar avisos del navegador» en el panel de notificaciones) y la
  pestaña no está visible o no tiene foco; si está mirando la app, el aviso llega
  igualmente como toast y en la campana.
- Las capturas de `capturas/` se regeneran al ejecutar `tests/ui_probe.py` y
  `tests/e2e_ui.py`.
