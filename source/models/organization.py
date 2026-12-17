from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from source.database.database import Base

if TYPE_CHECKING:
    from source.models.truck import Truck
    from source.models.user import User

# Velocidad máxima de la flota: sobre este valor el camión se marca en alerta.
# Cada organización elige el suyo; este es el único valor por defecto.
DEFAULT_SPEED_LIMIT_KMH = 90
MIN_SPEED_LIMIT_KMH = 20
MAX_SPEED_LIMIT_KMH = 160
# Umbrales del estado de un camión. Sin reporte durante `stale_after_min` se lo da
# por sin señal; debajo de `idle_below_kmh` está detenido (ruido del GPS parado).
DEFAULT_STALE_AFTER_MIN = 10
MIN_STALE_AFTER_MIN = 2
MAX_STALE_AFTER_MIN = 120
DEFAULT_IDLE_BELOW_KMH = 3
MIN_IDLE_BELOW_KMH = 1
MAX_IDLE_BELOW_KMH = 20


class Organization(Base):
    __tablename__ = "organizations"
    __table_args__ = (
        CheckConstraint(
            f"speed_limit_kmh BETWEEN {MIN_SPEED_LIMIT_KMH} AND {MAX_SPEED_LIMIT_KMH}",
            name="ck_organizations_speed_limit",
        ),
        CheckConstraint(
            f"stale_after_min BETWEEN {MIN_STALE_AFTER_MIN} AND {MAX_STALE_AFTER_MIN}",
            name="ck_organizations_stale_after",
        ),
        CheckConstraint(
            f"idle_below_kmh BETWEEN {MIN_IDLE_BELOW_KMH} AND {MAX_IDLE_BELOW_KMH}",
            name="ck_organizations_idle_below",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    invitation_code: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    # An invitation stays valid while it is neither revoked nor expired.
    # Null means "no expiry" and keeps organizations created before this
    # feature usable.
    invitation_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=None
    )
    invitation_revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=None
    )
    created_at: Mapped[datetime] = mapped_column(default=datetime.now)
    speed_limit_kmh: Mapped[int] = mapped_column(
        default=DEFAULT_SPEED_LIMIT_KMH,
        server_default=text(str(DEFAULT_SPEED_LIMIT_KMH)),
    )
    stale_after_min: Mapped[int] = mapped_column(
        default=DEFAULT_STALE_AFTER_MIN,
        server_default=text(str(DEFAULT_STALE_AFTER_MIN)),
    )
    idle_below_kmh: Mapped[int] = mapped_column(
        default=DEFAULT_IDLE_BELOW_KMH,
        server_default=text(str(DEFAULT_IDLE_BELOW_KMH)),
    )

    users: Mapped[list["User"]] = relationship(back_populates="organization")
    trucks: Mapped[list["Truck"]] = relationship(back_populates="organization")

    @property
    def invitation_active(self) -> bool:
        """Whether the current invitation code can still be used to register."""
        if self.invitation_revoked_at is not None:
            return False
        if self.invitation_expires_at is None:
            return True
        expires_at = self.invitation_expires_at
        # SQLite does not preserve timezones, so a value read back from it can
        # be naive even though the column is timezone-aware.
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        return expires_at > datetime.now(UTC)
