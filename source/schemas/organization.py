from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from source.models.organization import (
    MAX_IDLE_BELOW_KMH,
    MAX_SPEED_LIMIT_KMH,
    MAX_STALE_AFTER_MIN,
    MIN_IDLE_BELOW_KMH,
    MIN_SPEED_LIMIT_KMH,
    MIN_STALE_AFTER_MIN,
)


class OrganizationCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    # Null means the invitation never expires.
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)

    model_config = {"str_strip_whitespace": True}


class InvitationRotate(BaseModel):
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)


class OrganizationResponse(BaseModel):
    id: int
    name: str
    invitation_code: str
    invitation_expires_at: datetime | None
    invitation_revoked_at: datetime | None
    invitation_active: bool

    model_config = {"from_attributes": True}


class OrganizationSettings(BaseModel):
    speed_limit_kmh: int
    stale_after_min: int
    idle_below_kmh: int

    model_config = {"from_attributes": True}


class OrganizationSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Cualquier subconjunto; omitir un campo lo deja como está y `null` es un error.
    speed_limit_kmh: int | None = Field(
        default=None, ge=MIN_SPEED_LIMIT_KMH, le=MAX_SPEED_LIMIT_KMH
    )
    stale_after_min: int | None = Field(
        default=None, ge=MIN_STALE_AFTER_MIN, le=MAX_STALE_AFTER_MIN
    )
    idle_below_kmh: int | None = Field(
        default=None, ge=MIN_IDLE_BELOW_KMH, le=MAX_IDLE_BELOW_KMH
    )

    @field_validator("speed_limit_kmh", "stale_after_min", "idle_below_kmh")
    @classmethod
    def reject_null(cls, v: int | None) -> int:
        if v is None:
            raise ValueError("El campo no puede ser nulo")
        return v

    @model_validator(mode="after")
    def require_a_change(self) -> "OrganizationSettingsUpdate":
        if not self.model_fields_set:
            raise ValueError("Indicá al menos un ajuste")
        return self


class MemberResponse(BaseModel):
    id: int
    username: str
    full_name: str
    # `str` y no `EmailStr`: una sola fila con un email que hoy no valida no debe
    # dejar sin listado a toda la organización.
    email: str
    role: str
    disabled: bool

    model_config = {"from_attributes": True}


class MemberUpdate(BaseModel):
    """Cambios sobre un integrante: sólo viaja lo que cambia.

    `platform_admin` no está entre los roles asignables.
    """

    model_config = ConfigDict(extra="forbid")

    role: Literal["org_admin", "member"] | None = None
    disabled: bool | None = None

    @field_validator("role", "disabled")
    @classmethod
    def reject_null(cls, v: str | bool | None) -> str | bool:
        # Omitir un campo lo deja como está; mandar `null` es un error.
        if v is None:
            raise ValueError("El campo no puede ser nulo")
        return v
