"""Arma la aplicación ASGI del MCP remoto: `/mcp`, `/oauth/*` y sus metadatos."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route
from starlette.types import ASGIApp

from mcp.server.auth.handlers.authorize import AuthorizationHandler
from mcp.server.auth.handlers.metadata import MetadataHandler
from mcp.server.auth.handlers.register import RegistrationHandler
from mcp.server.auth.handlers.revoke import RevocationHandler
from mcp.server.auth.handlers.token import TokenHandler
from mcp.server.auth.middleware.client_auth import ClientAuthenticator
from mcp.server.auth.provider import ProviderTokenVerifier
from mcp.server.auth.routes import cors_middleware
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions
from mcp.server.transport_security import RequestBodyLimitMiddleware, TransportSecuritySettings
from mcp.shared.auth import OAuthMetadata
from source.database.database import SessionLocal
from source.mcp.api import abrir_cliente
from source.mcp.proveedor import ALCANCE, Proveedor
from source.mcp.server import crear_servidor
from source.services.oauth import add_to_query, resource_url
from source.services.rate_limit import client_network, limiter

MAX_CUERPO = 256 * 1024
MAX_CUERPO_OAUTH = 64 * 1024
# Por red de origen. Los clientes web comparten IP de salida: no pueden ser muy bajos.
REGISTROS_POR_HORA = 60
AUTORIZACIONES_POR_MINUTO = 60
TOKENS_POR_MINUTO = 120


def _frenar(request: Request, nombre: str, limite: int, ventana: int) -> Response | None:
    espera = limiter.hit(f"oauth-{nombre}:{client_network(request)}", limite, ventana)
    if not espera:
        return None
    return JSONResponse(
        {"error": "temporarily_unavailable", "error_description": "Demasiados pedidos"},
        status_code=429,
        headers={"Retry-After": str(espera), "Cache-Control": "no-store"},
    )


def _rutas_oauth(origen: str, proveedor: Proveedor) -> list[Route]:
    """Los manejadores del SDK bajo `/oauth`: `/register` ya es una página de la SPA."""
    recurso = resource_url(origen)
    autenticador = ClientAuthenticator(proveedor)
    metadatos = MetadataHandler(
        OAuthMetadata(
            issuer=origen,
            authorization_endpoint=f"{origen}/oauth/authorize",
            token_endpoint=f"{origen}/oauth/token",
            registration_endpoint=f"{origen}/oauth/register",
            revocation_endpoint=f"{origen}/oauth/revoke",
            scopes_supported=[ALCANCE],
            response_types_supported=["code"],
            grant_types_supported=["authorization_code", "refresh_token"],
            token_endpoint_auth_methods_supported=["none"],
            revocation_endpoint_auth_methods_supported=["none"],
            code_challenge_methods_supported=["S256"],
            authorization_response_iss_parameter_supported=True,
        )
    )
    registro = RegistrationHandler(
        proveedor,
        ClientRegistrationOptions(enabled=True, valid_scopes=[ALCANCE], default_scopes=[ALCANCE]),
    )
    autorizacion = AuthorizationHandler(proveedor)
    canje = TokenHandler(proveedor, autenticador)
    revocacion = RevocationHandler(proveedor, autenticador)

    async def registrar(request: Request) -> Response:
        return _frenar(request, "register", REGISTROS_POR_HORA, 3600) or await registro.handle(
            request
        )

    async def autorizar(request: Request) -> Response:
        if frenado := _frenar(request, "authorize", AUTORIZACIONES_POR_MINUTO, 60):
            return frenado
        respuesta = await autorizacion.handle(request)
        destino = respuesta.headers.get("location", "")
        if destino and not destino.startswith(f"{origen}/autorizar?"):
            # Un error que vuelve a la aplicación: el SDK no agrega `iss` (RFC 9207 §2).
            respuesta.headers["location"] = add_to_query(destino, iss=origen)
        return respuesta

    async def canjear(request: Request) -> Response:
        if frenado := _frenar(request, "token", TOKENS_POR_MINUTO, 60):
            return frenado
        formulario = await request.form()
        # El SDK recibe `resource` en este paso pero no lo compara (RFC 8707 §2.2).
        if any(valor and valor != recurso for valor in formulario.getlist("resource")):
            return JSONResponse(
                {"error": "invalid_target", "error_description": f"El único recurso es {recurso}"},
                status_code=400,
                headers={"Cache-Control": "no-store"},
            )
        return await canje.handle(request)

    async def revocar(request: Request) -> Response:
        return _frenar(request, "token", TOKENS_POR_MINUTO, 60) or await revocacion.handle(request)

    def acotada(app: ASGIApp) -> ASGIApp:
        return RequestBodyLimitMiddleware(app, MAX_CUERPO_OAUTH)

    publica = ["POST", "OPTIONS"]
    return [
        Route(
            "/.well-known/oauth-authorization-server",
            cors_middleware(metadatos.handle, ["GET", "OPTIONS"]),
            methods=["GET", "OPTIONS"],
        ),
        Route("/oauth/register", acotada(cors_middleware(registrar, publica)), methods=publica),
        # Sin CORS: acá se llega navegando, no con `fetch`.
        Route("/oauth/authorize", autorizar, methods=["GET", "POST"], max_body_size=MAX_CUERPO_OAUTH),
        Route("/oauth/token", acotada(cors_middleware(canjear, publica)), methods=publica),
        Route("/oauth/revoke", acotada(cors_middleware(revocar, publica)), methods=publica),
    ]


@asynccontextmanager
async def servir_mcp(app: FastAPI, origen: str, *, nombres: bool) -> AsyncIterator[ASGIApp]:
    """La aplicación del MCP, en marcha mientras dure el contexto."""
    # En niveles más bajos el SDK y httpx registran argumentos y direcciones consultadas.
    for registro in ("mcp", "httpx"):
        logging.getLogger(registro).setLevel(logging.WARNING)

    proveedor = Proveedor(origen, SessionLocal)
    servidor = crear_servidor(
        lambda: abrir_cliente(app),
        origen=origen,
        nombres=nombres,
        token_verifier=ProviderTokenVerifier(proveedor),
        auth=AuthSettings(
            issuer_url=origen,
            resource_server_url=resource_url(origen),
            required_scopes=[ALCANCE],
            scopes_supported=[ALCANCE],
            validate_token_resource=True,
        ),
    )
    aplicacion = servidor.streamable_http_app(
        streamable_http_path="/mcp",
        json_response=True,
        stateless_http=True,
        max_request_body_size=MAX_CUERPO,
        transport_security=TransportSecuritySettings(
            allowed_hosts=[urlsplit(origen).netloc], allowed_origins=[origen]
        ),
    )
    aplicacion.router.routes.extend(_rutas_oauth(origen, proveedor))
    async with servidor.session_manager.run():
        yield aplicacion
