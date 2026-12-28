"""«Continuar con Google» (OpenID Connect). Diseño en `odd/tasks/google-login.md`.

Sólo entra a cuentas que ya existen y que vincularon Google desde Ajustes: nunca
crea usuarios ni los reconoce por email. No se guarda ningún token de Google.
"""

import base64
import hashlib
import logging
import secrets
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any, Literal
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import RedirectResponse
from fastapi.routing import APIRoute
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from source import models, schemas
from source.database.config import settings
from source.database.database import get_db
from source.services.auth import (
    check_current_password,
    create_access_token,
    forbid_demo_account,
    get_current_user,
    is_demo_account,
)
from source.services.rate_limit import client_network, limiter

logger = logging.getLogger(__name__)

# Direcciones publicadas en https://accounts.google.com/.well-known/openid-configuration
AUTHORIZATION_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
# Google firma con cualquiera de las dos formas.
ISSUERS = ("https://accounts.google.com", "accounts.google.com")
SCOPE = "openid email"
GOOGLE_TIMEOUT_S = 10.0
CLOCK_SKEW_S = 60

COOKIE_PATH = "/auth/google"
CALLBACK_PATH = f"{COOKIE_PATH}/callback"
INTENT_COOKIE = "itertrack_google_intento"
RESULT_COOKIE = "itertrack_google_resultado"
INTENT_TTL = timedelta(minutes=10)
RESULT_TTL = timedelta(seconds=60)
# Con audiencia propia y sin `sub`, una cookie no sirve como sesión, ni como la
# otra cookie, ni como solicitud de `/oauth`; y al revés tampoco.
INTENT_AUDIENCE = "itertrack:google-intento"
RESULT_AUDIENCE = "itertrack:google-resultado"
MAX_PER_MINUTE = 30
NO_STORE = {"Cache-Control": "no-store"}

Mode = Literal["login", "link"]
Outcome = Literal[
    "ok", "sin_cuenta", "deshabilitada", "ya_usada", "cancelado", "vencido", "error"
]


class _HideCallbackQuery(logging.Filter):
    """El log de accesos de uvicorn no tiene que guardar el `code` de Google."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        # (cliente, método, ruta con consulta, versión de HTTP, estado)
        if isinstance(args, tuple) and len(args) == 5:
            path, mark, _query = str(args[2]).partition("?")
            if mark and path.rstrip("/").endswith(CALLBACK_PATH):
                record.args = (*args[:2], f"{path}?[oculto]", *args[3:])
        return True


logging.getLogger("uvicorn.access").addFilter(_HideCallbackQuery())


@dataclass(frozen=True)
class GoogleIdentity:
    sub: str
    email: str | None


def _http_client() -> httpx.Client:
    return httpx.Client(timeout=GOOGLE_TIMEOUT_S)


@lru_cache(maxsize=1)
def _jwks_client() -> jwt.PyJWKClient:
    """Uno solo por proceso: guarda las claves públicas de Google unos minutos."""
    return jwt.PyJWKClient(JWKS_URL, timeout=GOOGLE_TIMEOUT_S)


def _redirect_uri() -> str:
    return f"{settings.google_public_url}{CALLBACK_PATH}"


def _fetch_identity(code: str, code_verifier: str, nonce: str) -> GoogleIdentity:
    """Canjea el código y verifica el `id_token`. Cualquier falla lanza."""
    with _http_client() as client:
        answer = client.post(
            TOKEN_ENDPOINT,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "code_verifier": code_verifier,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uri": _redirect_uri(),
            },
        )
    answer.raise_for_status()
    id_token = answer.json()["id_token"]
    claims = jwt.decode(
        id_token,
        _jwks_client().get_signing_key_from_jwt(id_token).key,
        algorithms=["RS256"],
        audience=settings.google_client_id,
        issuer=ISSUERS,
        leeway=CLOCK_SKEW_S,
        options={"require": ["exp", "iat", "iss", "aud", "sub"], "strict_aud": True},
    )
    if not secrets.compare_digest(str(claims.get("nonce", "")).encode(), nonce.encode()):
        raise jwt.InvalidTokenError("nonce")
    sub = claims["sub"]
    if not isinstance(sub, str) or not 0 < len(sub) <= 255:
        raise jwt.InvalidTokenError("sub")
    email = claims.get("email")
    return GoogleIdentity(sub, email[:320] if isinstance(email, str) and email else None)


def _sign(claims: dict[str, Any], audience: str, ttl: timedelta) -> str:
    return jwt.encode(
        {**claims, "aud": audience, "exp": datetime.now(UTC) + ttl},
        settings.secret_key,
        algorithm=settings.jwt_algorithm,
    )


def _read(token: str | None, audience: str) -> dict[str, Any] | None:
    """Los datos de una cookie propia; `None` si falta, venció o no es nuestra."""
    if not token:
        return None
    try:
        return jwt.decode(
            token,
            settings.secret_key,
            algorithms=[settings.jwt_algorithm],
            audience=audience,
            options={"require": ["exp", "aud"]},
        )
    except jwt.PyJWTError:
        return None


def _set_cookie(
    response: Response,
    name: str,
    value: str,
    ttl: timedelta,
    samesite: Literal["lax", "strict"],
) -> None:
    response.set_cookie(
        name,
        value,
        max_age=int(ttl.total_seconds()),
        path=COOKIE_PATH,
        secure=settings.google_public_url.startswith("https://"),
        httponly=True,
        samesite=samesite,
    )


def _drop_cookie(response: Response, name: str, samesite: Literal["lax", "strict"]) -> None:
    response.delete_cookie(
        name,
        path=COOKIE_PATH,
        secure=settings.google_public_url.startswith("https://"),
        httponly=True,
        samesite=samesite,
    )


def _new_intent(mode: Mode, user: models.User | None = None) -> tuple[str, str]:
    """La dirección de Google a la que ir y el contenido de la cookie de intento."""
    state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    code_verifier = secrets.token_urlsafe(64)
    claims: dict[str, Any] = {
        "mode": mode,
        "state": state,
        "nonce": nonce,
        "code_verifier": code_verifier,
    }
    if user is not None:
        claims |= {"uid": user.id, "ver": user.token_version}
    challenge = base64.urlsafe_b64encode(hashlib.sha256(code_verifier.encode()).digest())
    query = urlencode(
        {
            "client_id": settings.google_client_id,
            "redirect_uri": _redirect_uri(),
            "response_type": "code",
            "scope": SCOPE,
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge.rstrip(b"=").decode(),
            "code_challenge_method": "S256",
            # En una computadora compartida, que se pueda elegir la cuenta.
            "prompt": "select_account",
        }
    )
    return f"{AUTHORIZATION_ENDPOINT}?{query}", _sign(claims, INTENT_AUDIENCE, INTENT_TTL)


def _back(mode: Mode, outcome: Outcome) -> RedirectResponse:
    """Vuelve a la pantalla con un código fijo y borra la cookie de intento."""
    path = "/ajustes" if mode == "link" else "/"
    response = RedirectResponse(f"{path}?google={outcome}", status_code=status.HTTP_303_SEE_OTHER)
    _drop_cookie(response, INTENT_COOKIE, "lax")
    return response


def _wait_seconds(action: str, request: Request) -> int:
    return limiter.hit(f"google-{action}:{client_network(request)}", MAX_PER_MINUTE, 60)


class _GoogleRoute(APIRoute):
    """Nada de esto se guarda en cachés, tampoco los errores."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original = super().get_route_handler()

        async def handler(request: Request) -> Response:
            try:
                response = await original(request)
            except RequestValidationError:
                # El `422` por defecto repite lo recibido, que acá es una contraseña.
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="El pedido no es válido.",
                    headers=NO_STORE,
                ) from None
            except HTTPException as error:
                error.headers = {**(error.headers or {}), **NO_STORE}
                raise
            response.headers.update(NO_STORE)
            return response

        return handler


def _require_enabled() -> None:
    if not settings.google_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No encontrado")


router = APIRouter(
    prefix=COOKIE_PATH,
    tags=["auth"],
    route_class=_GoogleRoute,
    dependencies=[Depends(_require_enabled)],
)


@router.get("/start")
def start(request: Request) -> RedirectResponse:
    # Es una navegación: pasado el tope vuelve a la pantalla, no muestra JSON.
    if _wait_seconds("start", request):
        return _back("login", "error")
    url, intent = _new_intent("login")
    response = RedirectResponse(url, status_code=status.HTTP_303_SEE_OTHER)
    _set_cookie(response, INTENT_COOKIE, intent, INTENT_TTL, "lax")
    return response


@router.post("/link", response_model=schemas.GoogleLinkResponse)
def link(
    payload: schemas.GoogleLinkRequest,
    response: Response,
    user: models.User = Depends(get_current_user),
):
    """Pide la contraseña: vincular agrega una llave permanente a la cuenta."""
    forbid_demo_account(user)
    check_current_password(user, payload.current_password)
    url, intent = _new_intent("link", user)
    _set_cookie(response, INTENT_COOKIE, intent, INTENT_TTL, "lax")
    return {"url": url}


@router.get("/callback")
def callback(
    request: Request,
    state: str = "",
    code: str = "",
    error: str = "",
    db: Session = Depends(get_db),
) -> RedirectResponse:
    """La vuelta de Google. Es `def` para que la red corra en un hilo aparte."""
    wait = _wait_seconds("callback", request)
    intent = _read(request.cookies.get(INTENT_COOKIE), INTENT_AUDIENCE)
    mode: Mode = intent["mode"] if intent else "login"
    if wait:
        return _back(mode, "error")
    # Antes que nada el `state`: sin él no se le pide nada a Google.
    if intent is None or not secrets.compare_digest(state.encode(), intent["state"].encode()):
        return _back(mode, "vencido")
    if error:
        return _back(mode, "cancelado" if error == "access_denied" else "error")
    if not code:
        return _back(mode, "error")
    try:
        identity = _fetch_identity(code, intent["code_verifier"], intent["nonce"])
    except Exception as failure:  # respuesta de un tercero: nunca un 500
        # Sólo el tipo: el mensaje puede traer el pedido o el token.
        logger.warning("Ingreso con Google rechazado: %s", type(failure).__name__)
        return _back(mode, "error")
    if mode == "link":
        return _link_account(db, intent, identity)
    return _enter(db, identity)


def _link_account(
    db: Session, intent: dict[str, Any], identity: GoogleIdentity
) -> RedirectResponse:
    # Se vuelve a mirar la cuenta: entre la ida y la vuelta pudo cambiar.
    user = db.get(models.User, intent["uid"])
    if user is None or user.token_version != intent["ver"]:
        return _back("link", "vencido")
    if user.disabled:
        return _back("link", "deshabilitada")
    if is_demo_account(user):
        return _back("link", "error")
    taken = select(models.User.id).where(
        models.User.google_sub == identity.sub, models.User.id != user.id
    )
    if db.scalar(taken) is not None:
        return _back("link", "ya_usada")
    user.google_sub = identity.sub
    user.google_email = identity.email
    try:
        db.commit()
    except IntegrityError:  # otra cuenta la vinculó al mismo tiempo
        db.rollback()
        return _back("link", "ya_usada")
    return _back("link", "ok")


def _enter(db: Session, identity: GoogleIdentity) -> RedirectResponse:
    user = db.scalar(select(models.User).where(models.User.google_sub == identity.sub))
    if user is None:
        return _back("login", "sin_cuenta")
    if user.disabled:
        return _back("login", "deshabilitada")
    response = _back("login", "ok")
    result = _sign({"uid": user.id, "ver": user.token_version}, RESULT_AUDIENCE, RESULT_TTL)
    _set_cookie(response, RESULT_COOKIE, result, RESULT_TTL, "strict")
    return response


@router.post("/session", response_model=schemas.Token)
def open_session(request: Request, response: Response, db: Session = Depends(get_db)):
    """Cambia la cookie de resultado por el JWT, que así nunca viaja en una URL."""
    wait = _wait_seconds("session", request)
    if wait:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Demasiados intentos. Probá de nuevo en unos minutos.",
            headers={"Retry-After": str(wait)},
        )
    claims = _read(request.cookies.get(RESULT_COOKIE), RESULT_AUDIENCE)
    user = db.get(models.User, claims["uid"]) if claims else None
    if claims is None or user is None or user.disabled or user.token_version != claims["ver"]:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="El ingreso con Google venció. Probá de nuevo.",
        )
    _drop_cookie(response, RESULT_COOKIE, "strict")
    token = create_access_token(data={"sub": user.username, "ver": user.token_version})
    return {"access_token": token, "token_type": "bearer"}


@router.get("", response_model=schemas.GoogleStatus)
def read_link(user: models.User = Depends(get_current_user)):
    return {"linked": user.google_sub is not None, "email": user.google_email}


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
def unlink(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)) -> None:
    """Todos conservan su contraseña: desvincular nunca deja a nadie afuera."""
    if user.google_sub is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="No hay una cuenta de Google vinculada"
        )
    user.google_sub = None
    user.google_email = None
    db.commit()
