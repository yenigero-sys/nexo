"""Transformación de filas SQLite a respuestas JSON públicas."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable

from . import store
from .utils import initials


def online_set(manager, user_ids: Iterable[int] | None = None) -> set[int]:
    return set(manager.online_ids(user_ids))


def user_public(row: sqlite3.Row, online_ids: set[int], include_email: bool = False) -> dict:
    data = {
        "id": row["id"],
        "name": row["name"],
        "avatar_color": row["avatar_color"],
        "initials": initials(row["name"]),
        "online": row["id"] in online_ids,
    }
    if include_email:
        data["email"] = row["email"]
    return data


def me_public(row: sqlite3.Row, online_ids: set[int]) -> dict:
    data = user_public(row, online_ids, include_email=True)
    data["timezone"] = row["timezone"]
    data["created_at"] = row["created_at"]
    return data


def message_public(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "conversation_id": row["conversation_id"],
        "sender_id": row["sender_id"],
        "sender_name": row["sender_name"],
        "sender_color": row["sender_color"],
        "body": row["body"],
        "created_at": row["created_at"],
    }


def conversation_public(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    viewer_id: int,
    online_ids: set[int],
) -> dict:
    member_rows = store.get_conversation_members(conn, row["id"])
    members = []
    viewer = None
    for member_row in member_rows:
        member = user_public(member_row, online_ids)
        member["last_read_message_id"] = member_row["last_read_message_id"]
        member["last_read_at"] = member_row["last_read_at"]
        members.append(member)
        if member_row["id"] == viewer_id:
            viewer = member_row

    if row["type"] == "direct":
        peer = next((m for m in member_rows if m["id"] != viewer_id), None)
        display_name = peer["name"] if peer else "Conversación"
        avatar_color = peer["avatar_color"] if peer else "#6C63FF"
        peer_id = peer["id"] if peer else None
    else:
        display_name = row["name"] or "Grupo"
        avatar_color = "#6C63FF"
        peer_id = None

    last = store.last_message(conn, row["id"])
    last_message = message_public(last) if last else None
    last_read_id = int(viewer["last_read_message_id"]) if viewer is not None else 0
    unread = store.unread_count(conn, row["id"], viewer_id, last_read_id)

    return {
        "id": row["id"],
        "type": row["type"],
        "name": row["name"],
        "display_name": display_name,
        "avatar_color": avatar_color,
        "peer_id": peer_id,
        "members": members,
        "last_message": last_message,
        "unread_count": unread,
        "last_read_message_id": last_read_id,
        "updated_at": last["created_at"] if last else row["created_at"],
        "created_at": row["created_at"],
    }


def appointment_public(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "description": row["description"],
        "location": row["location"],
        "starts_at": row["starts_at"],
        "ends_at": row["ends_at"],
        "reminder_minutes": row["reminder_minutes"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def notification_public(row: sqlite3.Row) -> dict:
    keys = row.keys()
    return {
        "id": row["id"],
        "kind": row["kind"],
        "title": row["title"],
        "body": row["body"],
        "appointment_id": row["appointment_id"],
        "appointment_starts_at": row["appointment_starts_at"] if "appointment_starts_at" in keys else None,
        "created_at": row["created_at"],
        "read_at": row["read_at"],
    }
