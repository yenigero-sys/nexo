"""Aplicación FastAPI de Nexo: REST, WebSocket y scheduler de recordatorios."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sqlite3
from contextlib import asynccontextmanager, contextmanager, suppress
from pathlib import Path
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from . import presenters, store
from .auth import (
    COOKIE_NAME,
    clear_auth_cookie,
    create_session,
    current_user,
    require_user,
    revoke_session,
    set_auth_cookie,
    websocket_user,
)
from .db import DEMO_EMAILS, DEMO_PASSWORD, connect, init_db
from .realtime import ConnectionManager
from .reminders import reminder_loop
from .schemas import (
    AppointmentCreate,
    AppointmentUpdate,
    ConversationCreate,
    LoginIn,
    MeUpdate,
    MessageCreate,
    RegisterIn,
)
from .security import hash_password, verify_password
from .utils import from_iso, now_iso, to_iso, valid_timezone

logger = logging.getLogger("nexo")

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = Path(__file__).resolve().parent / "static"
APP_NAME = "Nexo"
AVATAR_COLORS = ("#F26B5B", "#2A9D8F", "#E9A23B", "#6C63FF", "#D65DB1", "#3A86FF")


def _env_flag(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() not in {"0", "false", "no", "off"}


def _validation_message(exc: ValidationError) -> str:
    errors = exc.errors()
    if not errors:
        return "Revisa los datos ingresados."
    message = str(errors[0].get("msg", "Revisa los datos ingresados."))
    if message.startswith("Value error, "):
        message = message[len("Value error, ") :]
    return message


def _group_name(rows) -> str:
    firsts = [row["name"].strip().split()[0] for row in rows if row["name"].strip()]
    if not firsts:
        return "Nuevo grupo"
    if len(firsts) == 1:
        return firsts[0]
    if len(firsts) == 2:
        return f"{firsts[0]} y {firsts[1]}"
    if len(firsts) == 3:
        return f"{firsts[0]}, {firsts[1]} y {firsts[2]}"
    return f"{firsts[0]}, {firsts[1]} y {len(firsts) - 2} más"


def _event_int(value) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None


def create_app(
    db_path: str | Path | None = None,
    seed_demo: bool | None = None,
    reminder_poll: float | None = None,
) -> FastAPI:
    if db_path is None:
        configured = os.environ.get("NEXO_DB_PATH")
        db_path = Path(configured).expanduser() if configured else BASE_DIR / "data" / "nexo.db"
    db_path = Path(db_path)
    if seed_demo is None:
        seed_demo = _env_flag("NEXO_SEED_DEMO", True)
    if reminder_poll is None:
        reminder_poll = float(os.environ.get("NEXO_REMINDER_POLL", "5"))
    reminder_poll = max(0.25, float(reminder_poll))

    init_db(db_path, seed_demo=seed_demo)
    manager = ConnectionManager()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        task = asyncio.create_task(
            reminder_loop(app.state.manager, app.state.db_path, app.state.reminder_poll)
        )
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    app = FastAPI(
        title="Nexo · Mensajería y agenda",
        version="1.0.0",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.db_path = str(db_path)
    app.state.manager = manager
    app.state.seed_demo = seed_demo
    app.state.reminder_poll = reminder_poll

    # ------------------------------------------------------------------
    # Utilidades internas
    # ------------------------------------------------------------------

    @contextmanager
    def db(request_or_websocket):
        conn = connect(request_or_websocket.app.state.db_path)
        try:
            yield conn
        finally:
            conn.close()

    def online_ids() -> set[int]:
        return manager.online_ids()

    def conversation_for(conn, conversation_id: int, user_id: int):
        row = store.get_conversation(conn, conversation_id)
        if row is None or not store.is_member(conn, conversation_id, user_id):
            raise HTTPException(status_code=404, detail="Conversación no encontrada.")
        return row

    # ------------------------------------------------------------------
    # Middleware de seguridad y archivos estáticos
    # ------------------------------------------------------------------

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; connect-src 'self' ws: wss:; font-src 'self'; "
            "base-uri 'self'; form-action 'self'; frame-ancestors 'none'; object-src 'none'"
        )
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        elif request.url.path == "/":
            response.headers["Cache-Control"] = "no-cache"
        return response

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    # ------------------------------------------------------------------
    # Salud y configuración pública
    # ------------------------------------------------------------------

    @app.get("/api/health")
    async def health():
        return {"status": "ok", "app": APP_NAME, "version": app.version}

    @app.get("/api/auth/config")
    async def auth_config():
        demo = None
        if app.state.seed_demo:
            demo = {"email": DEMO_EMAILS[0], "password": DEMO_PASSWORD}
        return {"demo": demo}

    # ------------------------------------------------------------------
    # Autenticación
    # ------------------------------------------------------------------

    @app.post("/api/auth/register", status_code=201)
    async def register(payload: RegisterIn, request: Request, response: Response):
        password_hash = await asyncio.to_thread(hash_password, payload.password)
        timezone = valid_timezone(payload.timezone) or "UTC"
        color = AVATAR_COLORS[sum(ord(char) for char in payload.email) % len(AVATAR_COLORS)]
        with db(request) as conn:
            if store.get_user_by_email(conn, payload.email):
                raise HTTPException(status_code=409, detail="Ya existe una cuenta con ese correo.")
            try:
                user = store.create_user(
                    conn,
                    name=payload.name,
                    email=payload.email,
                    password_hash=password_hash,
                    avatar_color=color,
                    timezone=timezone,
                )
            except sqlite3.IntegrityError:
                raise HTTPException(status_code=409, detail="Ya existe una cuenta con ese correo.")
            token = create_session(conn, user["id"])
        set_auth_cookie(response, token)
        return {"user": presenters.me_public(user, online_ids())}

    @app.post("/api/auth/login")
    async def login(payload: LoginIn, response: Response, request: Request):
        with db(request) as conn:
            user = store.get_user_by_email(conn, payload.email)
            stored_hash = user["password_hash"] if user else ""
            token_to_use = None
            if user and await asyncio.to_thread(verify_password, payload.password, stored_hash):
                if payload.timezone:
                    timezone = valid_timezone(payload.timezone)
                    if timezone and timezone != user["timezone"]:
                        user = store.update_user_timezone(conn, user["id"], timezone)
                token_to_use = create_session(conn, user["id"])
        if user is None or token_to_use is None:
            raise HTTPException(status_code=401, detail="Correo o contraseña incorrectos.")
        set_auth_cookie(response, token_to_use)
        return {"user": presenters.me_public(user, online_ids())}

    @app.post("/api/auth/logout")
    async def logout(request: Request, response: Response):
        token = request.cookies.get(COOKIE_NAME)
        if token:
            with db(request) as conn:
                revoke_session(conn, token)
        clear_auth_cookie(response)
        return {"ok": True}

    @app.get("/api/auth/session")
    async def session(request: Request):
        # Comprobación inicial del cliente: 200 con user=null si no hay sesión,
        # para no ensuciar la consola del navegador con un 401 esperado.
        user = current_user(request)
        if user is None:
            return {"user": None}
        return {"user": presenters.me_public(user, online_ids())}

    @app.get("/api/auth/me")
    async def me(user=Depends(require_user)):
        return {"user": presenters.me_public(user, online_ids())}

    @app.patch("/api/auth/me")
    async def update_me(payload: MeUpdate, request: Request, user=Depends(require_user)):
        with db(request) as conn:
            updated = store.update_user_timezone(conn, user["id"], payload.timezone)
        return {"user": presenters.me_public(updated, online_ids())}

    # ------------------------------------------------------------------
    # Personas
    # ------------------------------------------------------------------

    @app.get("/api/users")
    async def users(request: Request, user=Depends(require_user)):
        with db(request) as conn:
            rows = store.list_users(conn, exclude_id=user["id"])
        return {
            "users": [presenters.user_public(row, online_ids(), include_email=True) for row in rows]
        }

    # ------------------------------------------------------------------
    # Conversaciones y mensajes
    # ------------------------------------------------------------------

    @app.get("/api/conversations")
    async def conversations(request: Request, user=Depends(require_user)):
        with db(request) as conn:
            rows = store.list_conversations_for_user(conn, user["id"])
            online = online_ids()
            data = [presenters.conversation_public(conn, row, user["id"], online) for row in rows]
        return {"conversations": data}

    @app.post("/api/conversations", status_code=201)
    async def create_conversation(
        payload: ConversationCreate, request: Request, user=Depends(require_user)
    ):
        member_ids = list(dict.fromkeys(uid for uid in payload.member_ids if uid != user["id"]))
        if not member_ids:
            raise HTTPException(status_code=422, detail="Elige al menos a otra persona.")
        with db(request) as conn:
            others = []
            for uid in member_ids:
                row = store.get_user(conn, uid)
                if row is None:
                    raise HTTPException(status_code=404, detail="Una de las personas ya no existe.")
                others.append(row)

            created = False
            if len(member_ids) == 1:
                peer_id = member_ids[0]
                direct_key = f"{min(user['id'], peer_id)}:{max(user['id'], peer_id)}"
                row = store.find_direct_conversation(conn, direct_key)
                if row is None:
                    row = store.create_conversation(
                        conn,
                        kind="direct",
                        name=None,
                        direct_key=direct_key,
                        created_by=user["id"],
                        members=[user["id"], peer_id],
                    )
                    created = True
            else:
                name = payload.name or _group_name(others)
                row = store.create_conversation(
                    conn,
                    kind="group",
                    name=name,
                    direct_key=None,
                    created_by=user["id"],
                    members=[user["id"], *member_ids],
                )
                created = True

            data = presenters.conversation_public(conn, row, user["id"], online_ids())
            recipients = store.member_ids(conn, row["id"])
        if created:
            await manager.broadcast(
                {"type": "conversation.created", "conversation_id": row["id"]},
                user_ids=recipients,
            )
        return {"conversation": data, "created": created}

    @app.get("/api/conversations/{conversation_id}/messages")
    async def messages(
        conversation_id: int,
        request: Request,
        limit: int = Query(default=50, ge=1, le=100),
        before_id: int | None = Query(default=None, ge=1),
        user=Depends(require_user),
    ):
        with db(request) as conn:
            conversation_for(conn, conversation_id, user["id"])
            rows, has_more = store.list_messages(
                conn, conversation_id, limit=limit, before_id=before_id
            )
        return {
            "messages": [presenters.message_public(row) for row in rows],
            "has_more": has_more,
            "conversation_id": conversation_id,
        }

    @app.post("/api/conversations/{conversation_id}/messages", status_code=201)
    async def send_message(
        conversation_id: int,
        payload: MessageCreate,
        request: Request,
        user=Depends(require_user),
    ):
        with db(request) as conn:
            conversation_for(conn, conversation_id, user["id"])
            row = store.add_message(
                conn, conversation_id=conversation_id, sender_id=user["id"], body=payload.body
            )
            message = presenters.message_public(row)
            recipients = store.member_ids(conn, conversation_id)
        await manager.broadcast(
            {"type": "message.new", "message": message}, user_ids=recipients
        )
        return {"message": message}

    @app.post("/api/conversations/{conversation_id}/read")
    async def mark_read(
        conversation_id: int, request: Request, user=Depends(require_user)
    ):
        with db(request) as conn:
            conversation_for(conn, conversation_id, user["id"])
            result = store.mark_conversation_read(conn, conversation_id, user["id"])
            recipients = store.member_ids(conn, conversation_id)
        if result["changed"]:
            await manager.broadcast(
                {
                    "type": "conversation.read",
                    "conversation_id": conversation_id,
                    "user_id": user["id"],
                    "last_read_message_id": result["last_read_message_id"],
                    "last_read_at": result["last_read_at"],
                },
                user_ids=recipients,
            )
        return result

    # ------------------------------------------------------------------
    # Agenda
    # ------------------------------------------------------------------

    @app.get("/api/appointments")
    async def appointments(request: Request, user=Depends(require_user)):
        with db(request) as conn:
            rows = store.list_appointments(conn, user["id"])
        return {"appointments": [presenters.appointment_public(row) for row in rows]}

    @app.post("/api/appointments", status_code=201)
    async def create_appointment(
        payload: AppointmentCreate, request: Request, user=Depends(require_user)
    ):
        with db(request) as conn:
            row = store.add_appointment(
                conn,
                user_id=user["id"],
                title=payload.title,
                description=payload.description,
                location=payload.location,
                starts_at=to_iso(payload.starts_at),
                ends_at=to_iso(payload.ends_at),
                reminder_minutes=payload.reminder_minutes,
            )
        return {"appointment": presenters.appointment_public(row)}

    @app.patch("/api/appointments/{appointment_id}")
    async def update_appointment(
        appointment_id: int,
        payload: AppointmentUpdate,
        request: Request,
        user=Depends(require_user),
    ):
        changes = payload.model_dump(exclude_unset=True)
        with db(request) as conn:
            existing = store.get_appointment(conn, appointment_id, user["id"])
            if existing is None:
                raise HTTPException(status_code=404, detail="Cita no encontrada.")
            merged = {
                "title": changes.get("title", existing["title"]),
                "description": changes.get("description", existing["description"]),
                "location": changes.get("location", existing["location"]),
                "starts_at": changes.get("starts_at", from_iso(existing["starts_at"])),
                "ends_at": changes.get("ends_at", from_iso(existing["ends_at"])),
                "reminder_minutes": changes.get("reminder_minutes", existing["reminder_minutes"]),
            }
            try:
                validated = AppointmentCreate(**merged)
            except ValidationError as exc:
                raise HTTPException(status_code=422, detail=_validation_message(exc))
            reset_reminder = (
                validated.starts_at != from_iso(existing["starts_at"])
                or validated.reminder_minutes != int(existing["reminder_minutes"])
            )
            values = {
                "title": validated.title,
                "description": validated.description,
                "location": validated.location,
                "starts_at": to_iso(validated.starts_at),
                "ends_at": to_iso(validated.ends_at),
                "reminder_minutes": validated.reminder_minutes,
            }
            row = store.update_appointment(
                conn,
                appointment_id=appointment_id,
                user_id=user["id"],
                values=values,
                reset_reminder=reset_reminder,
            )
        return {"appointment": presenters.appointment_public(row)}

    @app.delete("/api/appointments/{appointment_id}", status_code=204)
    async def remove_appointment(
        appointment_id: int, request: Request, user=Depends(require_user)
    ):
        with db(request) as conn:
            deleted = store.delete_appointment(conn, appointment_id, user["id"])
        if not deleted:
            raise HTTPException(status_code=404, detail="Cita no encontrada.")
        return Response(status_code=204)

    # ------------------------------------------------------------------
    # Notificaciones
    # ------------------------------------------------------------------

    @app.get("/api/notifications")
    async def notifications(
        request: Request,
        limit: int = Query(default=50, ge=1, le=100),
        user=Depends(require_user),
    ):
        with db(request) as conn:
            rows = store.list_notifications(conn, user["id"], limit=limit)
            unread = store.unread_notification_count(conn, user["id"])
        return {
            "notifications": [presenters.notification_public(row) for row in rows],
            "unread_count": unread,
        }

    @app.post("/api/notifications/read-all")
    async def read_all_notifications(request: Request, user=Depends(require_user)):
        with db(request) as conn:
            count, read_at = store.mark_all_notifications_read(conn, user["id"])
        if count:
            await manager.broadcast(
                {"type": "notifications.read_all", "read_at": read_at},
                user_ids=[user["id"]],
            )
        return {"updated": count, "read_at": read_at, "unread_count": 0}

    @app.post("/api/notifications/{notification_id}/read")
    async def read_notification(
        notification_id: int, request: Request, user=Depends(require_user)
    ):
        with db(request) as conn:
            row, changed = store.mark_notification_read(conn, notification_id, user["id"])
            if row is None:
                raise HTTPException(status_code=404, detail="Notificación no encontrada.")
            unread = store.unread_notification_count(conn, user["id"])
        if changed:
            await manager.broadcast(
                {
                    "type": "notification.read",
                    "id": notification_id,
                    "read_at": row["read_at"],
                },
                user_ids=[user["id"]],
            )
        return {"notification": presenters.notification_public(row), "unread_count": unread}

    # ------------------------------------------------------------------
    # WebSocket
    # ------------------------------------------------------------------

    async def ws_error(websocket: WebSocket, message: str) -> None:
        await websocket.send_json({"type": "error", "message": message})

    async def handle_socket_event(websocket: WebSocket, user, data: dict) -> None:
        event_type = data.get("type")

        if event_type == "ping":
            await websocket.send_json({"type": "pong"})
            return

        if event_type == "typing":
            conversation_id = _event_int(data.get("conversation_id"))
            if conversation_id is None:
                await ws_error(websocket, "Conversación no válida.")
                return
            with db(websocket) as conn:
                if not store.is_member(conn, conversation_id, user["id"]):
                    await ws_error(websocket, "Conversación no encontrada.")
                    return
                recipients = store.member_ids(conn, conversation_id)
            await manager.broadcast(
                {
                    "type": "typing",
                    "conversation_id": conversation_id,
                    "user_id": user["id"],
                    "name": user["name"],
                },
                user_ids=recipients,
                exclude_user=user["id"],
            )
            return

        if event_type == "read":
            conversation_id = _event_int(data.get("conversation_id"))
            if conversation_id is None:
                await ws_error(websocket, "Conversación no válida.")
                return
            with db(websocket) as conn:
                if not store.is_member(conn, conversation_id, user["id"]):
                    await ws_error(websocket, "Conversación no encontrada.")
                    return
                result = store.mark_conversation_read(conn, conversation_id, user["id"])
                recipients = store.member_ids(conn, conversation_id)
            if result["changed"]:
                await manager.broadcast(
                    {
                        "type": "conversation.read",
                        "conversation_id": conversation_id,
                        "user_id": user["id"],
                        "last_read_message_id": result["last_read_message_id"],
                        "last_read_at": result["last_read_at"],
                    },
                    user_ids=recipients,
                )
            return

        if event_type == "message.send":
            conversation_id = _event_int(data.get("conversation_id"))
            if conversation_id is None:
                await ws_error(websocket, "Conversación no válida.")
                return
            try:
                payload = MessageCreate(body=data.get("body"))
            except ValidationError as exc:
                await ws_error(websocket, _validation_message(exc))
                return
            with db(websocket) as conn:
                if not store.is_member(conn, conversation_id, user["id"]):
                    await ws_error(websocket, "Conversación no encontrada.")
                    return
                row = store.add_message(
                    conn,
                    conversation_id=conversation_id,
                    sender_id=user["id"],
                    body=payload.body,
                )
                message = presenters.message_public(row)
                recipients = store.member_ids(conn, conversation_id)
            await manager.broadcast(
                {"type": "message.new", "message": message}, user_ids=recipients
            )
            return

        await ws_error(websocket, "Tipo de evento no soportado.")

    @app.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket):
        origin = websocket.headers.get("origin")
        # Detrás de un proxy inverso (Render, etc.) el Origin público puede no
        # coincidir con el Host interno; se acepta también X-Forwarded-Host.
        allowed_hosts = set()
        for header in ("host", "x-forwarded-host"):
            value = websocket.headers.get(header)
            if value:
                allowed_hosts.add(value.split(",")[0].strip().lower())
        if origin and allowed_hosts:
            try:
                origin_host = urlparse(origin).netloc.lower()
            except ValueError:
                origin_host = ""
            if origin_host not in allowed_hosts:
                await websocket.close(code=4403)
                return

        user = websocket_user(websocket)
        if user is None:
            await websocket.close(code=4401)
            return

        await websocket.accept()
        try:
            await manager.register(user["id"], websocket)
            await websocket.send_json(
                {"type": "ready", "online": sorted(manager.online_ids())}
            )
            while True:
                raw = await websocket.receive_text()
                try:
                    data = json.loads(raw)
                except (json.JSONDecodeError, TypeError):
                    await ws_error(websocket, "Evento no válido.")
                    continue
                if not isinstance(data, dict):
                    await ws_error(websocket, "Evento no válido.")
                    continue
                await handle_socket_event(websocket, user, data)
        except WebSocketDisconnect:
            pass
        except RuntimeError:
            # El cliente puede cerrar mientras se envía una respuesta.
            logger.debug("WebSocket cerrado durante el envío", exc_info=True)
        finally:
            await manager.unregister(user["id"], websocket)

    # ------------------------------------------------------------------
    # Interfaz web
    # ------------------------------------------------------------------

    @app.get("/", include_in_schema=False)
    async def index():
        index_file = STATIC_DIR / "index.html"
        if not index_file.exists():
            raise HTTPException(status_code=503, detail="La interfaz web no está disponible.")
        return FileResponse(index_file, media_type="text/html")

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon():
        icon = STATIC_DIR / "favicon.svg"
        if icon.exists():
            return FileResponse(icon, media_type="image/svg+xml")
        raise HTTPException(status_code=404)

    return app


app = create_app()
