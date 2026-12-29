from datetime import UTC, datetime, time
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    Time,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from source.database.database import Base

if TYPE_CHECKING:
    from source.models.truck import Truck

# A 80 km/h y un reporte cada 10 s hay unos 220 m entre puntos: una zona más chica
# se puede cruzar sin que ningún punto caiga adentro.
MIN_GEOFENCE_RADIUS_M = 150
MAX_GEOFENCE_RADIUS_M = 5000


class Geofence(Base):
    """Zona circular vigilada por una organización.

    No es un `Depot`: el radio del depósito decide el progreso de los viajes y
    cambiarlo por seguridad los alteraría.
    """

    __tablename__ = "geofences"
    __table_args__ = (
        UniqueConstraint("organization_id", "name", name="uq_geofences_org_name"),
        CheckConstraint(
            f"radius_m BETWEEN {MIN_GEOFENCE_RADIUS_M} AND {MAX_GEOFENCE_RADIUS_M}",
            name="ck_geofences_radius",
        ),
        CheckConstraint(
            "(alert_from IS NULL) = (alert_to IS NULL)", name="ck_geofences_schedule"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id"), index=True
    )
    name: Mapped[str] = mapped_column(String(120))
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    radius_m: Mapped[int]
    alert_on_exit: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true")
    )
    alert_on_enter: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false")
    )
    # Hora local (`REPORT_TIMEZONE`). Sin horario se alerta todo el día.
    alert_from: Mapped[time | None] = mapped_column(Time, nullable=True)
    alert_to: Mapped[time | None] = mapped_column(Time, nullable=True)
    # Con `all_trucks` en falso valen sólo los de `geofence_trucks`.
    all_trucks: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true")
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )

    selected: Mapped[list["GeofenceTruck"]] = relationship(
        cascade="all, delete-orphan", order_by="GeofenceTruck.truck_id"
    )

    @property
    def truck_ids(self) -> list[int] | None:
        """Camiones elegidos; `None` si vale para toda la flota."""
        return None if self.all_trucks else [row.truck_id for row in self.selected]


class GeofenceTruck(Base):
    __tablename__ = "geofence_trucks"

    geofence_id: Mapped[int] = mapped_column(
        ForeignKey("geofences.id", ondelete="CASCADE"), primary_key=True
    )
    truck_id: Mapped[int] = mapped_column(
        ForeignKey("trucks.id"), primary_key=True, index=True
    )


class GeofenceState(Base):
    """De qué lado de la zona está cada camión, y el cambio sin confirmar."""

    __tablename__ = "geofence_states"

    geofence_id: Mapped[int] = mapped_column(
        ForeignKey("geofences.id", ondelete="CASCADE"), primary_key=True
    )
    truck_id: Mapped[int] = mapped_column(
        ForeignKey("trucks.id"), primary_key=True, index=True
    )
    # Null hasta que se evalúa el primer punto.
    inside: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    last_recorded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    pending_since: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    pending_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    pending_lng: Mapped[float | None] = mapped_column(Float, nullable=True)


class GeofenceEvent(Base):
    """Una entrada o salida confirmada.

    Copia la zona tal como era: el evento se tiene que poder explicar aunque
    después se edite o se borre.
    """

    __tablename__ = "geofence_events"
    __table_args__ = (
        CheckConstraint("kind IN ('enter','exit')", name="ck_geofence_events_kind"),
        Index(
            "ix_geofence_events_org_occurred",
            "organization_id",
            text("occurred_at DESC"),
            text("id DESC"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    # La organización del momento: un camión transferido no se lleva sus eventos.
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"))
    geofence_id: Mapped[int | None] = mapped_column(
        ForeignKey("geofences.id", ondelete="SET NULL"), nullable=True, index=True
    )
    truck_id: Mapped[int] = mapped_column(ForeignKey("trucks.id"), index=True)
    kind: Mapped[str] = mapped_column(String(8))
    # `occurred_at` lo midió el equipo; `detected_at` es cuándo se supo. Sin señal
    # pueden estar a horas de distancia.
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    is_alert: Mapped[bool] = mapped_column(Boolean)
    geofence_name: Mapped[str] = mapped_column(String(120))
    geofence_lat: Mapped[float] = mapped_column(Float)
    geofence_lng: Mapped[float] = mapped_column(Float)
    geofence_radius_m: Mapped[int]
    geofence_alert_from: Mapped[time | None] = mapped_column(Time, nullable=True)
    geofence_alert_to: Mapped[time | None] = mapped_column(Time, nullable=True)

    truck: Mapped["Truck"] = relationship()

    @property
    def plate(self) -> str:
        return self.truck.plate
