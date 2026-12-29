from datetime import datetime, time
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator

from source.models.geofence import MAX_GEOFENCE_RADIUS_M, MIN_GEOFENCE_RADIUS_M


def _local_time(value: time) -> time:
    if value.tzinfo is not None:
        raise ValueError("La hora es local: va sin zona horaria")
    return value


def _without_repeats(value: list[int]) -> list[int]:
    return sorted(set(value))


LocalTime = Annotated[time, AfterValidator(_local_time)]
TruckIds = Annotated[
    list[int], Field(min_length=1, max_length=500), AfterValidator(_without_repeats)
]


def _check_schedule(start: time | None, end: time | None) -> None:
    if (start is None) != (end is None):
        raise ValueError("alert_from y alert_to deben venir juntas o no venir")
    if start is not None and start == end:
        raise ValueError("alert_from y alert_to no pueden ser iguales")


class GeofenceCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    name: str = Field(..., min_length=2, max_length=120)
    lat: float = Field(..., ge=-90, le=90)
    lng: float = Field(..., ge=-180, le=180)
    radius_m: int = Field(default=200, ge=MIN_GEOFENCE_RADIUS_M, le=MAX_GEOFENCE_RADIUS_M)
    alert_on_exit: bool = True
    alert_on_enter: bool = False
    alert_from: LocalTime | None = None
    alert_to: LocalTime | None = None
    # `null` u omitido: todos los camiones de la organización.
    truck_ids: TruckIds | None = None
    enabled: bool = True

    @model_validator(mode="after")
    def check_schedule(self) -> "GeofenceCreate":
        _check_schedule(self.alert_from, self.alert_to)
        return self


class GeofenceUpdate(BaseModel):
    """Cambios sobre una zona: sólo viaja lo que cambia.

    En `truck_ids` y en el horario, `null` es un valor: toda la flota y todo el día.
    """

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=120)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    radius_m: int | None = Field(
        default=None, ge=MIN_GEOFENCE_RADIUS_M, le=MAX_GEOFENCE_RADIUS_M
    )
    alert_on_exit: bool | None = None
    alert_on_enter: bool | None = None
    alert_from: LocalTime | None = None
    alert_to: LocalTime | None = None
    truck_ids: TruckIds | None = None
    enabled: bool | None = None

    @field_validator(
        "name", "lat", "lng", "radius_m", "alert_on_exit", "alert_on_enter", "enabled"
    )
    @classmethod
    def reject_null(cls, v: str | float | bool | None) -> str | float | bool:
        if v is None:
            raise ValueError("El campo no puede ser nulo")
        return v

    @model_validator(mode="after")
    def check_pairs(self) -> "GeofenceUpdate":
        sent = self.model_fields_set
        if ("lat" in sent) != ("lng" in sent):
            raise ValueError("lat y lng deben venir juntas o no venir")
        if ("alert_from" in sent) != ("alert_to" in sent):
            raise ValueError("alert_from y alert_to deben venir juntas o no venir")
        _check_schedule(self.alert_from, self.alert_to)
        return self


class GeofenceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    lat: float
    lng: float
    radius_m: int
    alert_on_exit: bool
    alert_on_enter: bool
    alert_from: time | None
    alert_to: time | None
    truck_ids: list[int] | None
    enabled: bool


class GeofenceEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    geofence_id: int | None
    geofence_name: str
    geofence_lat: float
    geofence_lng: float
    geofence_radius_m: int
    geofence_alert_from: time | None
    geofence_alert_to: time | None
    truck_id: int
    plate: str
    kind: Literal["enter", "exit"]
    is_alert: bool
    occurred_at: datetime
    detected_at: datetime
    lat: float
    lng: float


class GeofenceEventPage(BaseModel):
    total: int
    items: list[GeofenceEventResponse]
