"""Consultas y operaciones de persistencia."""

from __future__ import annotations

import sqlite3

from .utils import now_iso

# ---------------------------------------------------------------------------
# Personas y sesiones
# ---------------------------------------------------------------------------


def get_user(conn: sqlite3.Connection, user_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def get_user_by_email(conn: sqlite3.Connection, email: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM users WHERE email = ? COLLATE NOCASE", (email,)
    ).fetchone()


def list_users(conn: sqlite3.Connection, exclude_id: int | None = None) -> list[sqlite3.Row]:
    if exclude_id is None:
        return conn.execute("SELECT * FROM users ORDER BY name COLLATE NOCASE, id").fetchall()
    return conn.execute(
        "SELECT * FROM users WHERE id != ? ORDER BY name COLLATE NOCASE, id", (exclude_id,)
    ).fetchall()


def create_user(
    conn: sqlite3.Connection,
    *,
    name: str,
    email: str,
    password_hash: str,
    avatar_color: str,
    timezone: str,
) -> sqlite3.Row:
    cur = conn.execute(
        """INSERT INTO users (name, email, password_hash, avatar_color, timezone, created_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (name, email, password_hash, avatar_color, timezone, now_iso()),
    )
    conn.commit()
    return get_user(conn, int(cur.lastrowid))


def update_user_timezone(conn: sqlite3.Connection, user_id: int, timezone: str) -> sqlite3.Row | None:
    conn.execute("UPDATE users SET timezone = ? WHERE id = ?", (timezone, user_id))
    conn.commit()
    return get_user(conn, user_id)


def count_users(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0])


# ---------------------------------------------------------------------------
# Conversaciones y mensajes
# ---------------------------------------------------------------------------


def get_conversation(conn: sqlite3.Connection, conversation_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,)).fetchone()


def find_direct_conversation(conn: sqlite3.Connection, direct_key: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM conversations WHERE direct_key = ?", (direct_key,)
    ).fetchone()


def list_conversations_for_user(conn: sqlite3.Connection, user_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT c.*
           FROM conversations c
           JOIN conversation_members cm ON cm.conversation_id = c.id AND cm.user_id = ?
           ORDER BY COALESCE(
               (SELECT MAX(m.created_at) FROM messages m WHERE m.conversation_id = c.id),
               c.created_at
           ) DESC, c.id DESC""",
        (user_id,),
    ).fetchall()


def get_conversation_members(conn: sqlite3.Connection, conversation_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT u.*, cm.last_read_message_id, cm.last_read_at, cm.joined_at
           FROM conversation_members cm
           JOIN users u ON u.id = cm.user_id
           WHERE cm.conversation_id = ?
           ORDER BY cm.joined_at, u.id""",
        (conversation_id,),
    ).fetchall()


def get_membership(
    conn: sqlite3.Connection, conversation_id: int, user_id: int
) -> sqlite3.Row | None:
    return conn.execute(
        """SELECT cm.*, c.type AS conversation_type
           FROM conversation_members cm
           JOIN conversations c ON c.id = cm.conversation_id
           WHERE cm.conversation_id = ? AND cm.user_id = ?""",
        (conversation_id, user_id),
    ).fetchone()


def is_member(conn: sqlite3.Connection, conversation_id: int, user_id: int) -> bool:
    return get_membership(conn, conversation_id, user_id) is not None


def member_ids(conn: sqlite3.Connection, conversation_id: int) -> list[int]:
    rows = conn.execute(
        "SELECT user_id FROM conversation_members WHERE conversation_id = ?", (conversation_id,)
    ).fetchall()
    return [int(row["user_id"]) for row in rows]


def create_conversation(
    conn: sqlite3.Connection,
    *,
    kind: str,
    name: str | None,
    direct_key: str | None,
    created_by: int,
    members: list[int],
    created_at: str | None = None,
) -> sqlite3.Row:
    timestamp = created_at or now_iso()
    cur = conn.execute(
        """INSERT INTO conversations (type, name, direct_key, created_by, created_at)
           VALUES (?, ?, ?, ?, ?)""",
        (kind, name, direct_key, created_by, timestamp),
    )
    conversation_id = int(cur.lastrowid)
    conn.executemany(
        """INSERT INTO conversation_members (conversation_id, user_id, joined_at)
           VALUES (?, ?, ?)""",
        [(conversation_id, user_id, timestamp) for user_id in members],
    )
    conn.commit()
    return get_conversation(conn, conversation_id)


def last_message(conn: sqlite3.Connection, conversation_id: int) -> sqlite3.Row | None:
    return conn.execute(
        """SELECT m.*, u.name AS sender_name, u.avatar_color AS sender_color
           FROM messages m
           JOIN users u ON u.id = m.sender_id
           WHERE m.conversation_id = ?
           ORDER BY m.id DESC
           LIMIT 1""",
        (conversation_id,),
    ).fetchone()


def unread_count(conn: sqlite3.Connection, conversation_id: int, user_id: int, last_read_id: int) -> int:
    row = conn.execute(
        """SELECT COUNT(*) AS total
           FROM messages
           WHERE conversation_id = ? AND id > ? AND sender_id != ?""",
        (conversation_id, last_read_id, user_id),
    ).fetchone()
    return int(row["total"])


def get_message(conn: sqlite3.Connection, message_id: int) -> sqlite3.Row | None:
    return conn.execute(
        """SELECT m.*, u.name AS sender_name, u.avatar_color AS sender_color
           FROM messages m
           JOIN users u ON u.id = m.sender_id
           WHERE m.id = ?""",
        (message_id,),
    ).fetchone()


def list_messages(
    conn: sqlite3.Connection,
    conversation_id: int,
    *,
    limit: int = 50,
    before_id: int | None = None,
) -> tuple[list[sqlite3.Row], bool]:
    limit = max(1, min(limit, 100))
    params: list[int] = [conversation_id]
    clause = ""
    if before_id is not None:
        clause = " AND m.id < ?"
        params.append(before_id)
    params.append(limit + 1)
    rows = conn.execute(
        f"""SELECT m.*, u.name AS sender_name, u.avatar_color AS sender_color
            FROM messages m
            JOIN users u ON u.id = m.sender_id
            WHERE m.conversation_id = ?{clause}
            ORDER BY m.id DESC
            LIMIT ?""",
        params,
    ).fetchall()
    has_more = len(rows) > limit
    rows = rows[:limit]
    rows.reverse()
    return rows, has_more


def add_message(
    conn: sqlite3.Connection,
    *,
    conversation_id: int,
    sender_id: int,
    body: str,
) -> sqlite3.Row:
    cur = conn.execute(
        "INSERT INTO messages (conversation_id, sender_id, body, created_at) VALUES (?, ?, ?, ?)",
        (conversation_id, sender_id, body, now_iso()),
    )
    conn.commit()
    row = get_message(conn, int(cur.lastrowid))
    assert row is not None
    return row


def mark_conversation_read(
    conn: sqlite3.Connection, conversation_id: int, user_id: int
) -> dict[str, object]:
    membership = get_membership(conn, conversation_id, user_id)
    assert membership is not None
    max_row = conn.execute(
        "SELECT COALESCE(MAX(id), 0) AS max_id FROM messages WHERE conversation_id = ?",
        (conversation_id,),
    ).fetchone()
    max_id = int(max_row["max_id"])
    current = int(membership["last_read_message_id"])
    if max_id > current:
        read_at = now_iso()
        conn.execute(
            """UPDATE conversation_members
               SET last_read_message_id = ?, last_read_at = ?
               WHERE conversation_id = ? AND user_id = ?""",
            (max_id, read_at, conversation_id, user_id),
        )
        conn.commit()
        return {"last_read_message_id": max_id, "last_read_at": read_at, "changed": True}
    return {
        "last_read_message_id": current,
        "last_read_at": membership["last_read_at"],
        "changed": False,
    }


# ---------------------------------------------------------------------------
# Citas
# ---------------------------------------------------------------------------


def list_appointments(conn: sqlite3.Connection, user_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM appointments WHERE user_id = ? ORDER BY starts_at, id", (user_id,)
    ).fetchall()


def get_appointment(conn: sqlite3.Connection, appointment_id: int, user_id: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM appointments WHERE id = ? AND user_id = ?", (appointment_id, user_id)
    ).fetchone()


def add_appointment(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    title: str,
    description: str,
    location: str,
    starts_at: str,
    ends_at: str,
    reminder_minutes: int,
) -> sqlite3.Row:
    timestamp = now_iso()
    cur = conn.execute(
        """INSERT INTO appointments
           (user_id, title, description, location, starts_at, ends_at,
            reminder_minutes, reminder_handled_at, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)""",
        (user_id, title, description, location, starts_at, ends_at, reminder_minutes, timestamp, timestamp),
    )
    conn.commit()
    row = get_appointment(conn, int(cur.lastrowid), user_id)
    assert row is not None
    return row


def update_appointment(
    conn: sqlite3.Connection,
    *,
    appointment_id: int,
    user_id: int,
    values: dict[str, object],
    reset_reminder: bool,
) -> sqlite3.Row | None:
    allowed = {"title", "description", "location", "starts_at", "ends_at", "reminder_minutes"}
    assignments: list[str] = []
    params: list[object] = []
    for key, value in values.items():
        if key in allowed:
            assignments.append(f"{key} = ?")
            params.append(value)
    if reset_reminder:
        assignments.append("reminder_handled_at = NULL")
    if not assignments:
        return get_appointment(conn, appointment_id, user_id)
    assignments.append("updated_at = ?")
    params.append(now_iso())
    params.extend([appointment_id, user_id])
    conn.execute(
        f"UPDATE appointments SET {', '.join(assignments)} WHERE id = ? AND user_id = ?",
        params,
    )
    conn.commit()
    return get_appointment(conn, appointment_id, user_id)


def delete_appointment(conn: sqlite3.Connection, appointment_id: int, user_id: int) -> bool:
    cur = conn.execute(
        "DELETE FROM appointments WHERE id = ? AND user_id = ?", (appointment_id, user_id)
    )
    conn.commit()
    return cur.rowcount > 0


def pending_reminder_appointments(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT a.*, u.timezone AS user_timezone
           FROM appointments a
           JOIN users u ON u.id = a.user_id
           WHERE a.reminder_handled_at IS NULL
           ORDER BY a.starts_at"""
    ).fetchall()


# ---------------------------------------------------------------------------
# Notificaciones
# ---------------------------------------------------------------------------

NOTIFICATION_SELECT = """
SELECT n.*, a.starts_at AS appointment_starts_at
FROM notifications n
LEFT JOIN appointments a ON a.id = n.appointment_id
"""


def get_notification(
    conn: sqlite3.Connection, notification_id: int, user_id: int
) -> sqlite3.Row | None:
    return conn.execute(
        NOTIFICATION_SELECT + " WHERE n.id = ? AND n.user_id = ?",
        (notification_id, user_id),
    ).fetchone()


def list_notifications(conn: sqlite3.Connection, user_id: int, limit: int = 50) -> list[sqlite3.Row]:
    limit = max(1, min(limit, 100))
    return conn.execute(
        NOTIFICATION_SELECT + " WHERE n.user_id = ? ORDER BY n.id DESC LIMIT ?",
        (user_id, limit),
    ).fetchall()


def unread_notification_count(conn: sqlite3.Connection, user_id: int) -> int:
    return int(
        conn.execute(
            "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND read_at IS NULL",
            (user_id,),
        ).fetchone()[0]
    )


def create_notification(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    kind: str,
    title: str,
    body: str,
    appointment_id: int | None = None,
    created_at: str | None = None,
) -> sqlite3.Row:
    cur = conn.execute(
        """INSERT INTO notifications (user_id, kind, title, body, appointment_id, created_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (user_id, kind, title, body, appointment_id, created_at or now_iso()),
    )
    notification_id = int(cur.lastrowid)
    conn.commit()
    row = get_notification(conn, notification_id, user_id)
    assert row is not None
    return row


def mark_notification_read(
    conn: sqlite3.Connection, notification_id: int, user_id: int
) -> tuple[sqlite3.Row | None, bool]:
    row = get_notification(conn, notification_id, user_id)
    if row is None:
        return None, False
    if row["read_at"] is not None:
        return row, False
    read_at = now_iso()
    conn.execute(
        "UPDATE notifications SET read_at = ? WHERE id = ? AND user_id = ? AND read_at IS NULL",
        (read_at, notification_id, user_id),
    )
    conn.commit()
    return get_notification(conn, notification_id, user_id), True


def mark_all_notifications_read(conn: sqlite3.Connection, user_id: int) -> tuple[int, str]:
    read_at = now_iso()
    cur = conn.execute(
        "UPDATE notifications SET read_at = ? WHERE user_id = ? AND read_at IS NULL",
        (read_at, user_id),
    )
    conn.commit()
    return cur.rowcount, read_at
