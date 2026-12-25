"""Lectura de la propia API, en memoria y con la identidad del token MCP."""

import logging
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any

import httpx
from fastapi import FastAPI

from mcp.server.auth.middleware.auth_context import get_access_token
from source.mcp.errores import ErrorApi, leer_json
from source.mcp.proveedor import Acceso
from source.services.auth import create_access_token
from source.services.rate_limit import limiter

logger = logging.getLogger(__name__)

DURACION_INTERNO = timedelta(seconds=60)
LLAMADAS_POR_MINUTO = 60


class ClienteApi:
    """Sólo pide con `GET`. Vale para una llamada a una herramienta."""

    def __init__(self, http: httpx.AsyncClient, acceso: Acceso) -> None:
        self._http = http
        self._acceso = acceso

    async def get(self, path: str, params: Mapping[str, str | int] | None = None) -> Any:
        """El JSON de `path`. `{organizacion}` se reemplaza por la de la persona."""
        # Uno por pedido: un reporte largo no deja vencido el del siguiente.
        token = create_access_token(
            {"sub": self._acceso.usuario, "ver": self._acceso.version, "solo_lectura": True},
            DURACION_INTERNO,
        )
        try:
            respuesta = await self._http.get(
                path.replace("{organizacion}", str(self._acceso.organizacion_id)),
                params=params,
                headers={"Authorization": f"Bearer {token}"},
            )
        except Exception:
            logger.exception("Falló la consulta interna de una herramienta MCP")
            raise ErrorApi("IterTrack tuvo un error interno: probá más tarde.") from None
        return leer_json(respuesta)


@asynccontextmanager
async def abrir_cliente(app: FastAPI) -> AsyncIterator[ClienteApi]:
    """La API tal como la ve quien dio el permiso, descontando una llamada de su cupo."""
    acceso = get_access_token()
    if not isinstance(acceso, Acceso):
        raise ErrorApi("Falta el permiso de IterTrack.")
    espera = limiter.hit(f"mcp:{acceso.permiso_id}", LLAMADAS_POR_MINUTO, 60)
    if espera:
        raise ErrorApi(f"Demasiadas consultas: probá de nuevo en {espera} segundos.")
    # Sin `trust_env`, un proxy del entorno no puede desviar el pedido fuera del proceso.
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://interno", trust_env=False
    ) as http:
        yield ClienteApi(http, acceso)
