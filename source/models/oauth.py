"""Aplicaciones externas que una persona autorizó a leer su flota (OAuth 2.1)."""

from datetime import UTC, datetime

from sqlalchemy import JSON, CheckConstraint, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from source.database.database import Base

TOKEN_ACCESS = "access"
TOKEN_REFRESH = "refresh"


class OAuthClient(Base):
    """Una aplicación registrada por sí misma: el nombre no está verificado."""

    __tablename__ = "oauth_clients"

    client_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    client_name: Mapped[str] = mapped_column(String(80))
    redirect_uris: Mapped[list[str]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )


class OAuthGrant(Base):
    """El permiso que una persona le dio a una aplicación.

    `token_version` es la del usuario al aceptar: cerrar todas las sesiones o cambiar
    la contraseña también corta el permiso.
    """

    __tablename__ = "oauth_grants"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    client_id: Mapped[str] = mapped_column(
        ForeignKey("oauth_clients.client_id", ondelete="CASCADE"), index=True
    )
    token_version: Mapped[int] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    # Recién al canjear el código: antes la persona aceptó, pero nadie se conectó.
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)


class OAuthCode(Base):
    """Código de autorización de un solo uso. Se guarda sólo su hash SHA-256."""

    __tablename__ = "oauth_codes"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    grant_id: Mapped[int] = mapped_column(
        ForeignKey("oauth_grants.id", ondelete="CASCADE"), index=True
    )
    code_challenge: Mapped[str] = mapped_column(String(43))
    # Hasta 500 al registrarla, más el puerto que puede variar en loopback.
    redirect_uri: Mapped[str] = mapped_column(String(510))
    redirect_uri_explicit: Mapped[bool] = mapped_column()
    resource: Mapped[str] = mapped_column(String(300))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)


class OAuthToken(Base):
    """Token opaco de acceso o de refresco. Se guarda sólo su hash SHA-256."""

    __tablename__ = "oauth_tokens"
    __table_args__ = (
        CheckConstraint("kind IN ('access', 'refresh')", name="ck_oauth_tokens_kind"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    grant_id: Mapped[int] = mapped_column(
        ForeignKey("oauth_grants.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(8))
    resource: Mapped[str] = mapped_column(String(300))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    # Sólo en los de refresco: cuándo se cambió por otro.
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
