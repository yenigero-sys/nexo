"""Conexión SQLite, esquema y datos de demostración."""

from __future__ import annotations

import sqlite3
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

from .security import hash_password
from .utils import initials, to_iso, utcnow

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    avatar_color TEXT NOT NULL DEFAULT '#F26B5B',
    timezone TEXT NOT NULL DEFAULT 'UTC',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);

CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT NOT NULL CHECK (type IN ('direct', 'group')),
    name TEXT,
    direct_key TEXT UNIQUE,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS conversation_members (
    conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    joined_at TEXT NOT NULL,
    last_read_message_id INTEGER NOT NULL DEFAULT 0,
    last_read_at TEXT,
    PRIMARY KEY (conversation_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_members_user ON conversation_members(user_id);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    sender_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages(conversation_id, id);

CREATE TABLE IF NOT EXISTS appointments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    starts_at TEXT NOT NULL,
    ends_at TEXT NOT NULL,
    reminder_minutes INTEGER NOT NULL DEFAULT 15,
    reminder_handled_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_appointments_user ON appointments(user_id, starts_at);
CREATE INDEX IF NOT EXISTS idx_appointments_pending ON appointments(reminder_handled_at, starts_at);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind TEXT NOT NULL DEFAULT 'appointment',
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    appointment_id INTEGER REFERENCES appointments(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    read_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications(user_id, id);
"""

DEMO_PASSWORD = "demo1234"
DEMO_EMAILS = ("ana@nexo.app", "luis@nexo.app", "sofia@nexo.app")


def connect(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def init_db(db_path: str | Path, seed_demo: bool = True) -> None:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        conn.commit()
        if seed_demo:
            seed_demo_data(conn)
    finally:
        conn.close()


def _ceil_half_hour(value: datetime) -> datetime:
    candidate = value.replace(second=0, microsecond=0)
    candidate += timedelta(minutes=(30 - candidate.minute % 30) % 30)
    if candidate < value:
        candidate += timedelta(minutes=30)
    return candidate


def seed_demo_data(conn: sqlite3.Connection) -> None:
    """Crea cuentas y contenido de ejemplo solo si la base está vacía."""
    if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
        return

    now = utcnow()
    now_s = to_iso(now)
    created_s = to_iso(now - timedelta(days=2))

    # --- Personas ---------------------------------------------------------
    people = [
        ("Ana Torres", "ana@nexo.app", "#F26B5B"),
        ("Luis Gómez", "luis@nexo.app", "#2A9D8F"),
        ("Sofía Ramírez", "sofia@nexo.app", "#E9A23B"),
    ]
    user_ids: dict[str, int] = {}
    for name, email, color in people:
        cur = conn.execute(
            """INSERT INTO users (name, email, password_hash, avatar_color, timezone, created_at)
               VALUES (?, ?, ?, ?, 'UTC', ?)""",
            (name, email, hash_password(DEMO_PASSWORD), color, created_s),
        )
        user_ids[email] = int(cur.lastrowid)

    ana = user_ids["ana@nexo.app"]
    luis = user_ids["luis@nexo.app"]
    sofia = user_ids["sofia@nexo.app"]

    # --- Conversaciones ---------------------------------------------------
    def add_conversation(
        kind: str,
        name: str | None,
        direct_key: str | None,
        members: list[int],
        conversation_created: str,
    ) -> int:
        cur = conn.execute(
            """INSERT INTO conversations (type, name, direct_key, created_by, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (kind, name, direct_key, members[0], conversation_created),
        )
        conversation_id = int(cur.lastrowid)
        conn.executemany(
            """INSERT INTO conversation_members (conversation_id, user_id, joined_at)
               VALUES (?, ?, ?)""",
            [(conversation_id, member, conversation_created) for member in members],
        )
        return conversation_id

    def add_message(conversation_id: int, sender_id: int, body: str, created_at: str) -> int:
        cur = conn.execute(
            "INSERT INTO messages (conversation_id, sender_id, body, created_at) VALUES (?, ?, ?, ?)",
            (conversation_id, sender_id, body, created_at),
        )
        return int(cur.lastrowid)

    def mark_read(conversation_id: int, user_id: int, message_id: int, at: str) -> None:
        conn.execute(
            """UPDATE conversation_members
               SET last_read_message_id = ?, last_read_at = ?
               WHERE conversation_id = ? AND user_id = ?""",
            (message_id, at, conversation_id, user_id),
        )

    # Ana <-> Luis
    direct_al = add_conversation(
        "direct", None, f"{min(ana, luis)}:{max(ana, luis)}", [ana, luis],
        to_iso(now - timedelta(days=1)),
    )
    add_message(direct_al, ana, "Hola Luis, ¿ya viste el borrador de la propuesta?", to_iso(now - timedelta(hours=2)))
    add_message(
        direct_al, luis,
        "Sí, lo revisé esta mañana. Me gusta la dirección; solo ajustaría los plazos.",
        to_iso(now - timedelta(hours=1, minutes=50)),
    )
    last_al = add_message(direct_al, ana, "Perfecto, hoy lo actualizo y te aviso.", to_iso(now - timedelta(hours=1, minutes=45)))
    mark_read(direct_al, ana, last_al, now_s)
    mark_read(direct_al, luis, last_al, now_s)

    # Ana <-> Sofía (un mensaje sin leer para Ana)
    direct_as = add_conversation(
        "direct", None, f"{min(ana, sofia)}:{max(ana, sofia)}", [ana, sofia],
        to_iso(now - timedelta(minutes=35)),
    )
    unread_as = add_message(direct_as, sofia, "Hola Ana, ¿nos vemos hoy en la demo?", to_iso(now - timedelta(minutes=25)))
    mark_read(direct_as, sofia, unread_as, now_s)

    # Grupo
    group = add_conversation(
        "group", "Equipo de lanzamiento", None, [ana, luis, sofia],
        to_iso(now - timedelta(days=2)),
    )
    add_message(group, sofia, "Buenas, ¿cómo va la campaña de lanzamiento?", to_iso(now - timedelta(hours=5)))
    add_message(group, luis, "El calendario está listo. Solo faltan las piezas de redes.", to_iso(now - timedelta(hours=4, minutes=50)))
    last_group = add_message(group, ana, "Genial, las comparto antes de la reunión de mañana.", to_iso(now - timedelta(hours=4, minutes=40)))
    for member in (ana, luis, sofia):
        mark_read(group, member, last_group, now_s)

    # --- Citas ------------------------------------------------------------
    def add_appointment(
        user_id: int,
        title: str,
        description: str,
        location: str,
        starts_at: datetime,
        duration_minutes: int,
        reminder_minutes: int,
        handled_at: str | None = None,
    ) -> int:
        cur = conn.execute(
            """INSERT INTO appointments
               (user_id, title, description, location, starts_at, ends_at,
                reminder_minutes, reminder_handled_at, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                user_id,
                title,
                description,
                location,
                to_iso(starts_at),
                to_iso(starts_at + timedelta(minutes=duration_minutes)),
                reminder_minutes,
                handled_at,
                now_s,
                now_s,
            ),
        )
        return int(cur.lastrowid)

    # Cita pasada de Ana, con su notificación ya emitida.
    past_start = now - timedelta(hours=3)
    past_appointment = add_appointment(
        ana,
        "Demo con Sofía",
        "Presentar el avance del proyecto y acordar los próximos pasos.",
        "Videollamada",
        past_start,
        45,
        15,
        handled_at=now_s,
    )
    conn.execute(
        """INSERT INTO notifications
           (user_id, kind, title, body, appointment_id, created_at, read_at)
           VALUES (?, 'appointment', ?, ?, ?, ?, NULL)""",
        (
            ana,
            "Recordatorio de cita",
            "Tu cita «Demo con Sofía» está en curso. ¡Que salga genial!",
            past_appointment,
            to_iso(past_start),
        ),
    )

    # Próximas citas de Ana.
    next_ana = _ceil_half_hour(now + timedelta(hours=2))
    add_appointment(
        ana,
        "Llamada con cliente",
        "Revisar el presupuesto y cerrar el alcance final del proyecto.",
        "Google Meet",
        next_ana,
        45,
        15,
    )

    tomorrow = (now + timedelta(days=1)).date()
    add_appointment(
        ana,
        "Planificación semanal",
        "Priorizar entregables y reservar bloques de enfoque.",
        "Oficina",
        datetime.combine(tomorrow, time(14, 0), tzinfo=timezone.utc),
        45,
        30,
    )
    add_appointment(
        ana,
        "Revisión de diseño",
        "Comentarios finales sobre la nueva pantalla de inicio.",
        "Sala 2",
        datetime.combine(tomorrow, time(18, 30), tzinfo=timezone.utc),
        60,
        15,
    )

    # Citas para las otras cuentas demo.
    add_appointment(
        luis,
        "Revisión de campaña",
        "Alinear mensajes y fechas de publicación.",
        "Videollamada",
        datetime.combine(tomorrow, time(15, 0), tzinfo=timezone.utc),
        30,
        15,
    )
    add_appointment(
        sofia,
        "Entrevista con usuario",
        "Sesión de preguntas sobre el flujo de registro.",
        "Google Meet",
        _ceil_half_hour(now + timedelta(hours=3)),
        45,
        30,
    )

    conn.commit()


if __name__ == "__main__":
    import os

    target = Path(os.environ.get("NEXO_DB_PATH", "data/nexo.db"))
    init_db(target, seed_demo=os.environ.get("NEXO_SEED_DEMO", "1") not in {"0", "false", "no"})
    print(f"Base preparada en {target.resolve()} · demo: {', '.join(DEMO_EMAILS)} / {DEMO_PASSWORD}")
