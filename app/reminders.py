"""Scheduler que convierte citas próximas en notificaciones en tiempo real."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

from . import presenters, store
from .db import connect
from .realtime import ConnectionManager
from .utils import from_iso, now_iso, reminder_body, utcnow

logger = logging.getLogger("nexo.reminders")

REMINDER_TITLE = "Recordatorio de cita"


async def process_due_reminders(
    manager: ConnectionManager,
    db_path: str,
    now: datetime | None = None,
) -> int:
    """Emite las notificaciones cuyo momento de aviso ya llegó.

    Una cita solo avisa mientras no haya terminado. Si el servidor estuvo
    detenido y la cita ya pasó, se marca como gestionada sin enviar un aviso
    extemporáneo. El UPDATE condicional evita duplicados entre ejecuciones.
    """
    current = now or utcnow()
    conn = connect(db_path)
    sent = 0
    try:
        for row in store.pending_reminder_appointments(conn):
            starts_at = from_iso(row["starts_at"])
            ends_at = from_iso(row["ends_at"])
            trigger_at = starts_at - timedelta(minutes=int(row["reminder_minutes"]))
            if current < trigger_at:
                continue

            if current > ends_at:
                conn.execute(
                    """UPDATE appointments SET reminder_handled_at = ?
                       WHERE id = ? AND reminder_handled_at IS NULL""",
                    (now_iso(), row["id"]),
                )
                conn.commit()
                continue

            body = reminder_body(
                row["title"],
                starts_at,
                ends_at,
                current,
                row["user_timezone"],
            )
            handled_at = now_iso()
            claimed = conn.execute(
                """UPDATE appointments SET reminder_handled_at = ?
                   WHERE id = ? AND reminder_handled_at IS NULL""",
                (handled_at, row["id"]),
            )
            if claimed.rowcount != 1:
                conn.rollback()
                continue

            cur = conn.execute(
                """INSERT INTO notifications
                   (user_id, kind, title, body, appointment_id, created_at, read_at)
                   VALUES (?, 'appointment', ?, ?, ?, ?, NULL)""",
                (row["user_id"], REMINDER_TITLE, body, row["id"], handled_at),
            )
            notification_id = int(cur.lastrowid)
            conn.commit()

            notification = store.get_notification(conn, notification_id, row["user_id"])
            if notification is not None:
                await manager.send_to_user(
                    row["user_id"],
                    {
                        "type": "notification.new",
                        "notification": presenters.notification_public(notification),
                    },
                )
            sent += 1
    finally:
        conn.close()
    return sent


async def reminder_loop(manager: ConnectionManager, db_path: str, interval: float) -> None:
    while True:
        try:
            await process_due_reminders(manager, db_path)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Falló el procesamiento de recordatorios")
        await asyncio.sleep(interval)
