"""Modelos de entrada de la API con validación en español."""

from __future__ import annotations

import re
from datetime import datetime, timezone

from pydantic import BaseModel, Field, field_validator, model_validator

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ALLOWED_REMINDERS = (0, 5, 15, 30, 60, 120, 1440)


def _clean_name(value):
    if isinstance(value, str):
        value = value.strip()
        if len(value) < 2:
            raise ValueError("El nombre debe tener al menos 2 caracteres.")
    return value


def _clean_email(value):
    if isinstance(value, str):
        value = value.strip().lower()
        if not EMAIL_RE.match(value) or len(value) > 254:
            raise ValueError("Ingresa un correo electrónico válido.")
    return value


def _clean_password(value):
    if isinstance(value, str):
        if len(value) < 8:
            raise ValueError("La contraseña debe tener al menos 8 caracteres.")
        if len(value) > 128:
            raise ValueError("La contraseña no puede superar los 128 caracteres.")
    return value


def _check_timezone(value):
    if value is not None and (not isinstance(value, str) or len(value) > 64):
        raise ValueError("Zona horaria no válida.")
    return value


class RegisterIn(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    email: str = Field(max_length=254)
    password: str
    timezone: str | None = Field(default=None, max_length=64)

    _v_name = field_validator("name", mode="before")(_clean_name)
    _v_email = field_validator("email", mode="before")(_clean_email)
    _v_password = field_validator("password", mode="before")(_clean_password)
    _v_timezone = field_validator("timezone")(_check_timezone)


class LoginIn(BaseModel):
    email: str = Field(max_length=254)
    password: str
    timezone: str | None = Field(default=None, max_length=64)

    _v_email = field_validator("email", mode="before")(_clean_email)
    _v_timezone = field_validator("timezone")(_check_timezone)


class MeUpdate(BaseModel):
    timezone: str = Field(min_length=1, max_length=64)

    @field_validator("timezone")
    @classmethod
    def v_timezone(cls, value: str) -> str:
        from .utils import valid_timezone

        if valid_timezone(value) is None:
            raise ValueError("Zona horaria no válida.")
        return value


class ConversationCreate(BaseModel):
    member_ids: list[int] = Field(min_length=1, max_length=50)
    name: str | None = Field(default=None, max_length=60)

    @field_validator("name", mode="before")
    @classmethod
    def clean_name(cls, value):
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class MessageCreate(BaseModel):
    body: str = Field(max_length=4000)

    @field_validator("body", mode="before")
    @classmethod
    def clean_body(cls, value):
        if isinstance(value, str):
            value = value.strip()
            if not value:
                raise ValueError("El mensaje no puede estar vacío.")
        return value


class AppointmentCreate(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    location: str = Field(default="", max_length=120)
    starts_at: datetime
    ends_at: datetime
    reminder_minutes: int = 15

    @field_validator("title", "description", "location", mode="before")
    @classmethod
    def clean_text(cls, value, info):
        if isinstance(value, str):
            value = value.strip()
        if info.field_name == "title" and not value:
            raise ValueError("El título de la cita es obligatorio.")
        return value

    @field_validator("starts_at", "ends_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("La fecha y la hora deben incluir zona horaria.")
        return value.astimezone(timezone.utc)

    @field_validator("reminder_minutes")
    @classmethod
    def valid_reminder(cls, value: int) -> int:
        if value not in ALLOWED_REMINDERS:
            raise ValueError("Elige un recordatorio válido.")
        return value

    @model_validator(mode="after")
    def valid_range(self):
        if self.ends_at <= self.starts_at:
            raise ValueError("La hora de fin debe ser posterior a la hora de inicio.")
        return self


class AppointmentUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    location: str | None = Field(default=None, max_length=120)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    reminder_minutes: int | None = None

    @field_validator("title", "description", "location", mode="before")
    @classmethod
    def clean_text(cls, value, info):
        if isinstance(value, str):
            value = value.strip()
        if info.field_name == "title" and value is not None and not value:
            raise ValueError("El título de la cita es obligatorio.")
        return value

    @field_validator("starts_at", "ends_at")
    @classmethod
    def require_timezone(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("La fecha y la hora deben incluir zona horaria.")
        return value.astimezone(timezone.utc)

    @field_validator("reminder_minutes")
    @classmethod
    def valid_reminder(cls, value: int | None) -> int | None:
        if value is not None and value not in ALLOWED_REMINDERS:
            raise ValueError("Elige un recordatorio válido.")
        return value

    @model_validator(mode="after")
    def has_changes(self):
        if not self.model_fields_set:
            raise ValueError("No hay cambios para guardar.")
        return self
