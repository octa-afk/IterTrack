"""Permiso de aplicaciones externas (MCP): consentimiento y aplicaciones conectadas.

Este módulo se carga siempre y no importa el SDK de MCP, que pesa unos 27 MB. El
servidor de autorización, que sí lo usa, está en `source/mcp/proveedor.py`.
"""

import hashlib
import secrets
from collections.abc import Callable, Coroutine
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from urllib.parse import urlencode, urlsplit, urlunsplit

import jwt
from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import AnyUrl
from sqlalchemy import ColumnElement, select
from sqlalchemy.orm import Session

from source import models, schemas
from source.database.config import settings
from source.database.database import get_db
from source.models.oauth import OAuthClient, OAuthCode, OAuthGrant
from source.models.user import ROLE_PLATFORM_ADMIN, User
from source.services.auth import get_current_user, is_demo_account
from source.services.rate_limit import client_network, limiter

CODE_TTL = timedelta(seconds=60)
REQUEST_TTL = timedelta(minutes=10)
# Con otra audiencia, una sesión no sirve como solicitud ni una solicitud como sesión.
REQUEST_AUDIENCE = "itertrack:oauth-solicitud"
CONSENT_MAX_PER_MINUTE = 60

LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "[::1]")


@dataclass(frozen=True)
class AuthorizationRequest:
    """Un pedido de permiso ya validado, que viaja firmado por el navegador."""

    client_id: str
    redirect_uri: str
    redirect_uri_explicit: bool
    code_challenge: str
    state: str | None


def hash_token(token: str) -> str:
    """SHA-256 alcanza: los códigos y tokens son aleatorios de 256 bits."""
    return hashlib.sha256(token.encode()).hexdigest()


def resource_url(origin: str) -> str:
    return f"{origin}/mcp"


def sign_request(request: AuthorizationRequest) -> str:
    claims = {
        **asdict(request),
        "aud": REQUEST_AUDIENCE,
        "exp": datetime.now(UTC) + REQUEST_TTL,
    }
    return jwt.encode(claims, settings.secret_key, algorithm=settings.jwt_algorithm)


def read_request(token: str) -> AuthorizationRequest:
    try:
        claims = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[settings.jwt_algorithm],
            audience=REQUEST_AUDIENCE,
            options={"require": ["exp", "aud"]},
        )
        return AuthorizationRequest(
            **{name: claims[name] for name in AuthorizationRequest.__dataclass_fields__}
        )
    except (jwt.PyJWTError, KeyError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El pedido de permiso venció o no es válido. Volvé a conectar la aplicación.",
        ) from None


def grant_is_active() -> tuple[ColumnElement[bool], ...]:
    """Condiciones, sobre `OAuthGrant` unido a `User`, para que un permiso siga valiendo."""
    return (
        OAuthGrant.revoked_at.is_(None),
        User.disabled.is_(False),
        User.role != ROLE_PLATFORM_ADMIN,
        User.token_version == OAuthGrant.token_version,
    )


def add_to_query(uri: str, **params: str | None) -> str:
    parts = urlsplit(uri)
    added = urlencode({name: value for name, value in params.items() if value is not None})
    return urlunsplit(parts._replace(query=f"{parts.query}&{added}" if parts.query else added))


def _redirect_host(uri: str) -> str:
    """A dónde vuelve la persona, dicho para que lo reconozca."""
    url = AnyUrl(uri)
    if url.scheme not in ("http", "https"):
        return f"{url.scheme}://{url.host}"
    return "esta computadora" if url.host in LOOPBACK_HOSTS else str(url.host)


class _TextDetailRoute(APIRoute):
    """La pantalla muestra `detail` tal cual: todo error lleva texto en español."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original = super().get_route_handler()

        async def handler(request: Request) -> Response:
            try:
                return await original(request)
            except RequestValidationError:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="El pedido no es válido.",
                ) from None
            except HTTPException as error:
                if error.status_code == status.HTTP_401_UNAUTHORIZED:
                    # Sin cabecera, FastAPI contesta «Not authenticated».
                    error.detail = "Iniciá sesión para continuar."
                raise

        return handler


def _require_enabled() -> None:
    if not settings.mcp_public_url:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No encontrado")


def _limit_consent(request: Request) -> None:
    wait = limiter.hit(f"oauth-consent:{client_network(request)}", CONSENT_MAX_PER_MINUTE, 60)
    if wait:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Demasiados intentos. Probá de nuevo en unos minutos.",
            headers={"Retry-After": str(wait)},
        )


def _connectable_user(user: models.User = Depends(get_current_user)) -> models.User:
    if user.role == ROLE_PLATFORM_ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Una cuenta de administración de la plataforma no puede conectar aplicaciones: "
            "ve los datos de todas las empresas.",
        )
    return user


def _private_account(user: models.User = Depends(_connectable_user)) -> models.User:
    if is_demo_account(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="La cuenta demo es compartida: no muestra sus aplicaciones conectadas.",
        )
    return user


router = APIRouter(
    prefix="/oauth",
    tags=["oauth"],
    route_class=_TextDetailRoute,
    dependencies=[Depends(_require_enabled)],
)


def _load_request(db: Session, token: str) -> tuple[AuthorizationRequest, OAuthClient]:
    request = read_request(token)
    client = db.get(OAuthClient, request.client_id)
    if client is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La aplicación ya no está registrada. Volvé a conectarla.",
        )
    return request, client


@router.get(
    "/consent", response_model=schemas.ConsentInfo, dependencies=[Depends(_limit_consent)]
)
def read_consent(
    solicitud: str = "",
    db: Session = Depends(get_db),
    user: models.User = Depends(_connectable_user),
):
    request, client = _load_request(db, solicitud)
    return schemas.ConsentInfo(
        client_name=client.client_name,
        redirect_host=_redirect_host(request.redirect_uri),
        username=user.username,
        full_name=user.full_name,
        organization=user.organization.name,
    )


@router.post(
    "/consent", response_model=schemas.ConsentRedirect, dependencies=[Depends(_limit_consent)]
)
def decide_consent(
    decision: schemas.ConsentDecision,
    response: Response,
    db: Session = Depends(get_db),
    user: models.User = Depends(_connectable_user),
):
    """Acepta o rechaza. Aprobar dos veces la misma solicitud crea dos permisos, pero
    ambos códigos exigen el `code_verifier`, que sólo tiene la aplicación."""
    request, client = _load_request(db, decision.solicitud)
    response.headers["Cache-Control"] = "no-store"
    # `iss` le permite a la aplicación comprobar quién le responde (RFC 9207).
    back = {"state": request.state, "iss": settings.mcp_public_url}
    if not decision.aprobar:
        return {"redirect_to": add_to_query(request.redirect_uri, error="access_denied", **back)}

    code = secrets.token_urlsafe(32)
    grant = OAuthGrant(
        user_id=user.id, client_id=client.client_id, token_version=user.token_version
    )
    db.add(grant)
    db.flush()
    db.add(
        OAuthCode(
            code_hash=hash_token(code),
            grant_id=grant.id,
            code_challenge=request.code_challenge,
            redirect_uri=request.redirect_uri,
            redirect_uri_explicit=request.redirect_uri_explicit,
            resource=resource_url(settings.mcp_public_url),
            expires_at=datetime.now(UTC) + CODE_TTL,
        )
    )
    db.commit()
    return {"redirect_to": add_to_query(request.redirect_uri, code=code, **back)}


def _utc(moment: datetime | None) -> datetime | None:
    # SQLite no conserva la zona, y la pantalla la necesita para mostrar la hora local.
    return moment.replace(tzinfo=UTC) if moment and moment.tzinfo is None else moment


@router.get("/applications", response_model=list[schemas.ConnectedApplication])
def list_applications(
    db: Session = Depends(get_db), user: models.User = Depends(_private_account)
):
    rows = db.execute(
        select(OAuthGrant, OAuthClient.client_name)
        .join(User, User.id == OAuthGrant.user_id)
        .join(OAuthClient, OAuthClient.client_id == OAuthGrant.client_id)
        .where(
            OAuthGrant.user_id == user.id, OAuthGrant.activated_at.is_not(None), *grant_is_active()
        )
        .order_by(OAuthGrant.activated_at.desc(), OAuthGrant.id.desc())
    )
    return [
        {
            "id": grant.id,
            "client_name": name,
            "connected_at": _utc(grant.activated_at),
            "last_used_at": _utc(grant.last_used_at),
        }
        for grant, name in rows
    ]


@router.delete("/applications/{application_id}", status_code=status.HTTP_204_NO_CONTENT)
def disconnect_application(
    application_id: Annotated[int, Path(le=2**31 - 1)],
    db: Session = Depends(get_db),
    user: models.User = Depends(_private_account),
) -> None:
    grant = db.scalar(
        select(OAuthGrant).where(
            OAuthGrant.id == application_id,
            OAuthGrant.user_id == user.id,
            OAuthGrant.revoked_at.is_(None),
        )
    )
    if grant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="No existe esa aplicación conectada"
        )
    grant.revoked_at = datetime.now(UTC)
    db.commit()
