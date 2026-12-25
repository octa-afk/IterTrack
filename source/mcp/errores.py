"""Errores de la API traducidos a mensajes para quien pregunta.

Ningún mensaje lleva contraseñas, tokens ni trazas.
"""

from typing import Any

import httpx

from source.mcp.formato import limpiar_texto


class ErrorApi(Exception):
    def __init__(self, mensaje: str, estado: int | None = None) -> None:
        super().__init__(mensaje)
        self.estado = estado


def _detalle(respuesta: httpx.Response) -> str | None:
    try:
        detalle = respuesta.json()["detail"]
    except (ValueError, KeyError, TypeError):
        return None
    return limpiar_texto(detalle) if isinstance(detalle, str) else None


def error_de_respuesta(respuesta: httpx.Response) -> ErrorApi:
    estado = respuesta.status_code
    if estado == 401:
        mensaje = "El permiso ya no es válido (401): volvé a conectar IterTrack."
    elif estado == 403:
        mensaje = "La API denegó el acceso (403): la cuenta puede estar deshabilitada."
    elif estado == 404:
        mensaje = "No se encontró lo pedido (404)."
    elif estado == 422:
        detalle = _detalle(respuesta)
        mensaje = "La API rechazó la consulta (422)" + (f": {detalle}" if detalle else ".")
    elif estado == 429:
        espera = respuesta.headers.get("Retry-After", "")
        cuando = f" en {espera} segundos" if espera.isdigit() else " en unos minutos"
        mensaje = f"Demasiados pedidos (429): probá de nuevo{cuando}."
    elif estado >= 500:
        mensaje = f"La API tuvo un error interno ({estado}): probá más tarde."
    else:
        mensaje = f"La API respondió con un error ({estado})."
    return ErrorApi(mensaje, estado)


def leer_json(respuesta: httpx.Response) -> Any:
    """El cuerpo de un `200`; cualquier otra cosa es un `ErrorApi`."""
    if respuesta.status_code != 200:
        raise error_de_respuesta(respuesta)
    try:
        return respuesta.json()
    except ValueError:
        raise ErrorApi("La API devolvió una respuesta que no es JSON.") from None
