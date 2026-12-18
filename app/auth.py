"""Sesiones por cookie y dependencias de autenticación."""

from __future__ import annotations

import os
from datetime import timedelta

from fastapi import HTTPException, Request, Response, WebSocket

from .db import connect
from .security import hash_token, new_session_token
from .utils import now_iso, to_iso, utcnow

COOKIE_NAME = "nexo_session"
SESSION_TTL_DAYS = 30
COOKIE_SECURE = os.environ.get("NEXO_COOKIE_SECURE", "0").lower() in {"1", "true", "yes"}


def create_session(conn, user_id: int) -> str:
    token = new_session_token()
    now = utcnow()
    conn.execute(
        "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
        (
            hash_token(token),
            user_id,
            to_iso(now),
            to_iso(now + timedelta(days=SESSION_TTL_DAYS)),
        ),
    )
    # Limpieza oportunista de sesiones caducadas.
    conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now_iso(),))
    conn.commit()
    return token


def user_for_token(conn, token: str):
    if not token:
        return None
    return conn.execute(
        """SELECT u.*
           FROM sessions s
           JOIN users u ON u.id = s.user_id
           WHERE s.token_hash = ? AND s.expires_at > ?""",
        (hash_token(token), now_iso()),
    ).fetchone()


def revoke_session(conn, token: str) -> None:
    if token:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (hash_token(token),))
        conn.commit()


def set_auth_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=SESSION_TTL_DAYS * 24 * 60 * 60,
        httponly=True,
        samesite="lax",
        secure=COOKIE_SECURE,
        path="/",
    )


def clear_auth_cookie(response: Response) -> None:
    response.delete_cookie(
        key=COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=COOKIE_SECURE,
    )


def current_user(request: Request):
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    conn = connect(request.app.state.db_path)
    try:
        return user_for_token(conn, token)
    finally:
        conn.close()


def require_user(request: Request):
    user = current_user(request)
    if user is None:
        raise HTTPException(
            status_code=401,
            detail="Tu sesión expiró. Inicia sesión de nuevo.",
            headers={"WWW-Authenticate": "Cookie"},
        )
    return user


def websocket_user(websocket: WebSocket):
    token = websocket.cookies.get(COOKIE_NAME)
    if not token:
        return None
    conn = connect(websocket.app.state.db_path)
    try:
        return user_for_token(conn, token)
    finally:
        conn.close()
