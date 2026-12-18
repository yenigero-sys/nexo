"""Utilidades compartidas de fechas, zonas horarias y texto."""

from __future__ import annotations

import math
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

MONTHS_ES = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def to_iso(value: datetime | None = None) -> str:
    """Serializa un datetime como ISO 8601 UTC con milisegundos."""
    dt = value or utcnow()
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def now_iso() -> str:
    return to_iso(utcnow())


def from_iso(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def resolve_timezone(name: str | None):
    """Devuelve una zona IANA válida; si no, UTC."""
    if name:
        try:
            return ZoneInfo(name)
        except Exception:
            pass
    return timezone.utc


def valid_timezone(name: str | None) -> str | None:
    if not name or len(name) > 64:
        return None
    try:
        ZoneInfo(name)
    except Exception:
        return None
    return name


def initials(name: str) -> str:
    parts = [part for part in name.strip().split() if part]
    if not parts:
        return "?"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[-1][0]).upper()


def format_duration(minutes: int) -> str:
    minutes = max(1, minutes)
    if minutes < 60:
        return f"{minutes} min"
    hours, rest = divmod(minutes, 60)
    if rest:
        return f"{hours} h {rest} min"
    return f"{hours} h"


def reminder_body(
    title: str,
    starts_at: datetime,
    ends_at: datetime,
    now: datetime,
    timezone_name: str | None,
) -> str:
    """Construye el texto en español de un recordatorio de cita."""
    tz = resolve_timezone(timezone_name)
    start_local = starts_at.astimezone(tz)
    end_local = ends_at.astimezone(tz)
    now_local = now.astimezone(tz)
    clock = start_local.strftime("%H:%M")

    if now >= starts_at:
        return f"Tu cita «{title}» está en curso hasta las {end_local.strftime('%H:%M')}."

    minutes_left = max(1, math.ceil((starts_at - now).total_seconds() / 60))
    if minutes_left <= 360:
        return f"Tu cita «{title}» comienza en {format_duration(minutes_left)}."

    day_offset = (start_local.date() - now_local.date()).days
    if day_offset == 0:
        return f"Tu cita «{title}» es hoy a las {clock}."
    if day_offset == 1:
        return f"Tu cita «{title}» es mañana a las {clock}."
    return (
        f"Tu cita «{title}» es el {start_local.day} de "
        f"{MONTHS_ES[start_local.month - 1]} a las {clock}."
    )
