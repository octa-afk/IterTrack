from datetime import UTC, datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from source.database.database import Base


class Device(Base):
    __tablename__ = "devices"
    __table_args__ = (
        CheckConstraint(
            "protocol IN ('http', 'teltonika')",
            name="ck_devices_protocol",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    identifier: Mapped[str] = mapped_column(String(64), unique=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    active: Mapped[bool] = mapped_column(default=True)
    # How the device reports: HTTP ingest (ESP32) or the Teltonika TCP gateway.
    protocol: Mapped[str] = mapped_column(
        String(16), default="http", server_default="http"
    )
    # A device belongs to the organization that owns the truck it was provisioned
    # for. Nullable only for rows created before this column existed; provisioning
    # always sets it from the assigned truck.
    organization_id: Mapped[int | None] = mapped_column(
        ForeignKey("organizations.id"), nullable=True
    )
    # Desde cuándo es de su organización actual. Se completa al reasignarlo: lo
    # anterior es de otra empresa y no se le muestra a la nueva. Null = siempre.
    organization_since: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )


class DeviceAssignment(Base):
    __tablename__ = "device_assignments"
    __table_args__ = (
        Index(
            "uq_device_assignments_open_device",
            "device_id",
            unique=True,
            postgresql_where=text("valid_to IS NULL"),
            sqlite_where=text("valid_to IS NULL"),
        ),
        Index(
            "uq_device_assignments_open_truck",
            "truck_id",
            unique=True,
            postgresql_where=text("valid_to IS NULL"),
            sqlite_where=text("valid_to IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id"))
    truck_id: Mapped[int] = mapped_column(ForeignKey("trucks.id"))
    valid_from: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
