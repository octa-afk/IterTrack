"""Servidor de autorización OAuth 2.1 sobre los modelos de IterTrack.

El SDK pone el protocolo (validación de pedidos, PKCE S256, formato de respuestas); acá
están las reglas propias y la persistencia. SQLAlchemy es síncrono: cada operación corre
en un hilo, con una sesión propia que se cierra al terminar.
"""

import re
import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from pydantic import AnyUrl
from sqlalchemy import delete, or_, select, update
from sqlalchemy.orm import Session, sessionmaker
from starlette.concurrency import run_in_threadpool

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    OAuthAuthorizationServerProvider,
    RefreshToken,
    RegistrationError,
    TokenError,
)
from mcp.shared.auth import InvalidRedirectUriError, OAuthClientInformationFull, OAuthToken
from source.mcp.formato import limpiar_texto
from source.models import oauth as tablas
from source.models.oauth import TOKEN_ACCESS, TOKEN_REFRESH, OAuthClient, OAuthCode, OAuthGrant
from source.models.user import User
from source.services.oauth import (
    LOOPBACK_HOSTS,
    AuthorizationRequest,
    add_to_query,
    grant_is_active,
    hash_token,
    resource_url,
    sign_request,
)

ALCANCE = "flota:leer"
DURACION_ACCESO = timedelta(hours=1)
DURACION_REFRESCO = timedelta(days=30)
# Dos pedidos simultáneos del mismo cliente pueden presentar el mismo refresh.
TOLERANCIA_REFRESCO = timedelta(seconds=60)
# Lo vencido se conserva un rato: así un código repetido tarde todavía se reconoce y la
# purga no compite con un canje en curso.
MARGEN_PURGA = timedelta(hours=1)
CLIENTE_SIN_USO = timedelta(days=7)
# `last_used_at` no necesita más precisión, y así no se escribe en cada pedido.
PRECISION_USO = timedelta(minutes=1)

MAX_REDIRECT_URIS = 10
MAX_LARGO_URI = 500
MAX_LARGO_NOMBRE = 80
ESQUEMAS_PROHIBIDOS = {
    "about", "blob", "data", "file", "filesystem", "ftp", "javascript", "vbscript",
    "view-source", "ws", "wss",
}  # fmt: skip
DESAFIO_S256 = re.compile(r"[A-Za-z0-9_-]{43}")
# Metadatos que se aceptan en el registro pero no se guardan: la respuesta no los repite.
NO_GUARDADOS = (
    "client_uri", "logo_uri", "contacts", "tos_uri", "policy_uri", "jwks_uri", "jwks",
    "software_id", "software_version",
)  # fmt: skip


def _es_loopback(url: AnyUrl) -> bool:
    return (
        url.scheme == "http"
        and url.host in LOOPBACK_HOSTS
        and url.username is None
        and url.password is None
    )


def _sin_puerto(url: AnyUrl) -> tuple[str | None, ...]:
    return url.host, url.path, url.query, url.fragment


def _revisar_redirect_uri(url: AnyUrl) -> str | None:
    """Por qué no se acepta la dirección de retorno, o `None` si sirve."""
    if len(str(url)) > MAX_LARGO_URI:
        return f"redirect_uri supera los {MAX_LARGO_URI} caracteres"
    if "#" in str(url) or url.username is not None or url.password is not None:
        return "redirect_uri no puede llevar fragmento ni credenciales"
    if not url.host:
        return "redirect_uri tiene que llevar un host"
    if url.scheme in ESQUEMAS_PROHIBIDOS:
        return "redirect_uri usa un esquema que no se acepta"
    if url.scheme == "http" and not _es_loopback(url):
        return "redirect_uri tiene que ser https (http sólo en la propia computadora)"
    return None


class ClienteRegistrado(OAuthClientInformationFull):
    def validate_redirect_uri(self, redirect_uri: AnyUrl | None) -> AnyUrl:
        """En loopback el puerto puede variar (RFC 8252 §7.3); el resto se compara exacto."""
        if redirect_uri is not None and _es_loopback(redirect_uri):
            for registrada in self.redirect_uris or []:
                if _es_loopback(registrada) and _sin_puerto(registrada) == _sin_puerto(redirect_uri):
                    return redirect_uri
            raise InvalidRedirectUriError("redirect_uri no está registrada")
        return super().validate_redirect_uri(redirect_uri)


class Acceso(AccessToken):
    """Token verificado, con la identidad que usan las herramientas."""

    permiso_id: int
    usuario: str
    version: int
    organizacion_id: int


def _invalido() -> TokenError:
    return TokenError("invalid_grant", "El código o token no es válido")


def _segundos(momento: datetime) -> int:
    # SQLite no conserva la zona.
    return int((momento if momento.tzinfo else momento.replace(tzinfo=UTC)).timestamp())


def _revocar(db: Session, permiso_id: int) -> None:
    db.execute(
        update(OAuthGrant)
        .where(OAuthGrant.id == permiso_id, OAuthGrant.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )
    db.commit()


def _purgar(db: Session) -> None:
    """Borra lo que ya no sirve. Un permiso sin códigos ni tokens no puede volver a usarse."""
    limite = datetime.now(UTC) - MARGEN_PURGA
    db.execute(delete(OAuthCode).where(OAuthCode.expires_at < limite))
    db.execute(delete(tablas.OAuthToken).where(tablas.OAuthToken.expires_at < limite))
    db.execute(
        delete(OAuthGrant).where(
            ~select(OAuthCode.id).where(OAuthCode.grant_id == OAuthGrant.id).exists(),
            ~select(tablas.OAuthToken.id)
            .where(tablas.OAuthToken.grant_id == OAuthGrant.id)
            .exists(),
        )
    )
    db.execute(
        delete(OAuthClient).where(
            OAuthClient.created_at < datetime.now(UTC) - CLIENTE_SIN_USO,
            ~select(OAuthGrant.id).where(OAuthGrant.client_id == OAuthClient.client_id).exists(),
        )
    )


class Proveedor(OAuthAuthorizationServerProvider[AuthorizationCode, RefreshToken, AccessToken]):
    def __init__(self, origen: str, sesiones: sessionmaker[Session]) -> None:
        self._origen = origen
        self._recurso = resource_url(origen)
        self._sesiones = sesiones

    async def _en_hilo[T](self, tarea: Callable[[Session], T]) -> T:
        def correr() -> T:
            with self._sesiones() as db:
                return tarea(db)

        return await run_in_threadpool(correr)

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        if "\x00" in client_id:  # Postgres no lo admite en un texto
            return None
        fila = await self._en_hilo(lambda db: db.get(OAuthClient, client_id))
        if fila is None:
            return None
        return ClienteRegistrado(
            client_id=fila.client_id,
            client_name=fila.client_name,
            redirect_uris=[AnyUrl(uri) for uri in fila.redirect_uris],
            token_endpoint_auth_method="none",
            scope=ALCANCE,
        )

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        """Guarda la aplicación y deja en `client_info`, que es la respuesta, lo que rige."""
        uris = [AnyUrl(str(uri)) for uri in client_info.redirect_uris or []]
        if not 1 <= len(uris) <= MAX_REDIRECT_URIS:
            raise RegistrationError(
                "invalid_redirect_uri", f"Se aceptan de 1 a {MAX_REDIRECT_URIS} redirect_uris"
            )
        for uri in uris:
            if motivo := _revisar_redirect_uri(uri):
                raise RegistrationError("invalid_redirect_uri", motivo)

        nombre = limpiar_texto(client_info.client_name, MAX_LARGO_NOMBRE) or "Aplicación sin nombre"
        client_info.client_name = nombre
        client_info.scope = ALCANCE
        client_info.grant_types = ["authorization_code", "refresh_token"]
        client_info.response_types = ["code"]
        # Cliente público: si el SDK generó un secreto, se descarta.
        client_info.token_endpoint_auth_method = "none"
        client_info.client_secret = None
        client_info.client_secret_expires_at = None
        for campo in NO_GUARDADOS:
            setattr(client_info, campo, None)

        def guardar(db: Session) -> None:
            _purgar(db)
            db.add(
                OAuthClient(
                    client_id=client_info.client_id,
                    client_name=nombre,
                    redirect_uris=[str(uri) for uri in uris],
                )
            )
            db.commit()

        await self._en_hilo(guardar)

    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        """Manda a la pantalla de permiso con el pedido firmado."""
        if params.resource and params.resource != self._recurso:
            raise AuthorizeError("invalid_target", f"El único recurso es {self._recurso}")
        if not DESAFIO_S256.fullmatch(params.code_challenge):
            raise AuthorizeError("invalid_request", "code_challenge no es un desafío S256")
        solicitud = sign_request(
            AuthorizationRequest(
                client_id=client.client_id,
                redirect_uri=str(params.redirect_uri),
                redirect_uri_explicit=params.redirect_uri_provided_explicitly,
                code_challenge=params.code_challenge,
                state=params.state,
            )
        )
        return add_to_query(f"{self._origen}/autorizar", solicitud=solicitud)

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        def buscar(db: Session) -> AuthorizationCode | None:
            codigo = db.scalar(
                select(OAuthCode)
                .join(OAuthGrant, OAuthGrant.id == OAuthCode.grant_id)
                .join(User, User.id == OAuthGrant.user_id)
                .where(
                    OAuthCode.code_hash == hash_token(authorization_code),
                    OAuthGrant.client_id == client.client_id,
                    *grant_is_active(),
                )
            )
            if codigo is None:
                return None
            if codigo.used_at is not None:
                # Dos usos: uno de los dos no es de la aplicación (RFC 6749 §4.1.2).
                _revocar(db, codigo.grant_id)
                return None
            return AuthorizationCode(
                code=authorization_code,
                scopes=[ALCANCE],
                expires_at=_segundos(codigo.expires_at),
                client_id=client.client_id,
                code_challenge=codigo.code_challenge,
                redirect_uri=AnyUrl(codigo.redirect_uri),
                redirect_uri_provided_explicitly=codigo.redirect_uri_explicit,
                resource=codigo.resource,
            )

        return await self._en_hilo(buscar)

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        code_hash = hash_token(authorization_code.code)

        def canjear(db: Session) -> OAuthToken:
            ahora = datetime.now(UTC)
            permiso_id = db.scalar(
                update(OAuthCode)
                .where(OAuthCode.code_hash == code_hash, OAuthCode.used_at.is_(None))
                .values(used_at=ahora)
                .returning(OAuthCode.grant_id)
            )
            if permiso_id is None:
                # Otro pedido lo canjeó entre la lectura y acá.
                repetido = db.scalar(
                    select(OAuthCode.grant_id).where(OAuthCode.code_hash == code_hash)
                )
                if repetido is not None:
                    _revocar(db, repetido)
                raise _invalido()
            db.execute(
                update(OAuthGrant).where(OAuthGrant.id == permiso_id).values(activated_at=ahora)
            )
            return self._emitir(db, permiso_id)

        return await self._en_hilo(canjear)

    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RefreshToken | None:
        """Devuelve también uno ya usado: la rotación decide si eso revoca el permiso."""

        def buscar(db: Session) -> RefreshToken | None:
            token = db.scalar(
                select(tablas.OAuthToken)
                .join(OAuthGrant, OAuthGrant.id == tablas.OAuthToken.grant_id)
                .join(User, User.id == OAuthGrant.user_id)
                .where(
                    tablas.OAuthToken.token_hash == hash_token(refresh_token),
                    tablas.OAuthToken.kind == TOKEN_REFRESH,
                    OAuthGrant.client_id == client.client_id,
                    *grant_is_active(),
                )
            )
            if token is None:
                return None
            return RefreshToken(
                token=refresh_token,
                client_id=client.client_id,
                scopes=[ALCANCE],
                expires_at=_segundos(token.expires_at),
                resource=token.resource,
            )

        return await self._en_hilo(buscar)

    async def exchange_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes: list[str]
    ) -> OAuthToken:
        token_hash = hash_token(refresh_token.token)

        def rotar(db: Session) -> OAuthToken:
            ahora = datetime.now(UTC)
            permiso_id = db.scalar(
                update(tablas.OAuthToken)
                .where(
                    tablas.OAuthToken.token_hash == token_hash, tablas.OAuthToken.used_at.is_(None)
                )
                .values(used_at=ahora)
                .returning(tablas.OAuthToken.grant_id)
            )
            if permiso_id is None:
                repetido = db.scalar(
                    select(tablas.OAuthToken.grant_id).where(
                        tablas.OAuthToken.token_hash == token_hash,
                        tablas.OAuthToken.used_at < ahora - TOLERANCIA_REFRESCO,
                    )
                )
                if repetido is not None:
                    _revocar(db, repetido)
                raise _invalido()
            return self._emitir(db, permiso_id)

        return await self._en_hilo(rotar)

    def _emitir(self, db: Session, permiso_id: int) -> OAuthToken:
        ahora = datetime.now(UTC)
        acceso, refresco = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        for valor, tipo, duracion in (
            (acceso, TOKEN_ACCESS, DURACION_ACCESO),
            (refresco, TOKEN_REFRESH, DURACION_REFRESCO),
        ):
            db.add(
                tablas.OAuthToken(
                    token_hash=hash_token(valor),
                    grant_id=permiso_id,
                    kind=tipo,
                    resource=self._recurso,
                    expires_at=ahora + duracion,
                )
            )
        db.commit()
        return OAuthToken(
            access_token=acceso,
            refresh_token=refresco,
            expires_in=int(DURACION_ACCESO.total_seconds()),
            scope=ALCANCE,
        )

    async def load_access_token(self, token: str) -> Acceso | None:
        def verificar(db: Session) -> Acceso | None:
            ahora = datetime.now(UTC)
            fila = db.execute(
                select(tablas.OAuthToken, OAuthGrant, User)
                .join(OAuthGrant, OAuthGrant.id == tablas.OAuthToken.grant_id)
                .join(User, User.id == OAuthGrant.user_id)
                .where(
                    tablas.OAuthToken.token_hash == hash_token(token),
                    tablas.OAuthToken.kind == TOKEN_ACCESS,
                    tablas.OAuthToken.expires_at > ahora,
                    *grant_is_active(),
                )
            ).first()
            if fila is None:
                return None
            guardado, permiso, usuario = fila
            acceso = Acceso(
                token=token,
                client_id=permiso.client_id,
                scopes=[ALCANCE],
                expires_at=_segundos(guardado.expires_at),
                resource=guardado.resource,
                subject=str(usuario.id),
                permiso_id=permiso.id,
                usuario=usuario.username,
                version=usuario.token_version,
                organizacion_id=usuario.organization_id,
            )
            db.execute(
                update(OAuthGrant)
                .where(
                    OAuthGrant.id == permiso.id,
                    or_(
                        OAuthGrant.last_used_at.is_(None),
                        OAuthGrant.last_used_at < ahora - PRECISION_USO,
                    ),
                )
                .values(last_used_at=ahora)
                .execution_options(synchronize_session=False)
            )
            db.commit()
            return acceso

        return await self._en_hilo(verificar)

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        def revocar(db: Session) -> None:
            permiso_id = db.scalar(
                select(tablas.OAuthToken.grant_id).where(
                    tablas.OAuthToken.token_hash == hash_token(token.token)
                )
            )
            if permiso_id is not None:
                _revocar(db, permiso_id)

        await self._en_hilo(revocar)
