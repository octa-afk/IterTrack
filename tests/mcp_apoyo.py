"""Pasos del flujo OAuth y del protocolo MCP que comparten los tests, sin atajos."""

import base64
import hashlib
import secrets
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import parse_qs, urlsplit

from source.models.user import User
from source.services.auth import hash_password

ORIGEN = "https://flota.example.com"
RECURSO = f"{ORIGEN}/mcp"
CLAVE = "clavedeprueba123"
RETORNO = "https://app.example.net/retorno"


@lru_cache(maxsize=1)
def _hash() -> str:
    return hash_password(CLAVE)


def crear_usuario(db, organizacion, usuario, rol="member"):
    fila = User(
        username=usuario,
        email=f"{usuario}@example.com",
        full_name="NOMBRE-CUENTA",
        hashed_password=_hash(),
        organization_id=organizacion.id,
        role=rol,
    )
    db.add(fila)
    db.commit()
    return fila


def sesion(http, usuario="lector") -> dict[str, str]:
    respuesta = http.post("/auth/login", data={"username": usuario, "password": CLAVE})
    assert respuesta.status_code == 200, respuesta.text
    return {"Authorization": f"Bearer {respuesta.json()['access_token']}"}


def registrar(http, **datos):
    return http.post(
        "/oauth/register", json={"client_name": "Asistente", "redirect_uris": [RETORNO], **datos}
    )


def nueva_app(http, **datos) -> str:
    respuesta = registrar(http, **datos)
    assert respuesta.status_code == 201, respuesta.text
    return respuesta.json()["client_id"]


def pkce() -> tuple[str, str]:
    verificador = secrets.token_urlsafe(48)
    resumen = hashlib.sha256(verificador.encode()).digest()
    return verificador, base64.urlsafe_b64encode(resumen).decode().rstrip("=")


def autorizar(http, client_id, desafio, **cambios):
    """`None` en `cambios` quita el parámetro."""
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": RETORNO,
        "code_challenge": desafio,
        "code_challenge_method": "S256",
        "state": "estado-1",
        "scope": "flota:leer",
        "resource": RECURSO,
        **cambios,
    }
    return http.get("/oauth/authorize", params={k: v for k, v in params.items() if v is not None})


def parametros(url: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


def solicitar(http, client_id, desafio, **cambios) -> str:
    respuesta = autorizar(http, client_id, desafio, **cambios)
    assert respuesta.status_code == 302, respuesta.text
    destino = respuesta.headers["location"]
    assert destino.startswith(f"{ORIGEN}/autorizar?solicitud="), destino
    return parametros(destino)["solicitud"]


def decidir(http, cabeceras, solicitud, aprobar=True):
    return http.post(
        "/oauth/consent", headers=cabeceras, json={"solicitud": solicitud, "aprobar": aprobar}
    )


def canjear(http, client_id, codigo, verificador, **cambios):
    datos = {
        "grant_type": "authorization_code",
        "client_id": client_id,
        "code": codigo,
        "code_verifier": verificador,
        "redirect_uri": RETORNO,
        **cambios,
    }
    return http.post("/oauth/token", data={k: v for k, v in datos.items() if v is not None})


def refrescar(http, client_id, refresco, **cambios):
    datos = {"grant_type": "refresh_token", "client_id": client_id, "refresh_token": refresco}
    return http.post("/oauth/token", data={**datos, **cambios})


@dataclass
class Codigo:
    client_id: str
    codigo: str
    verificador: str


@dataclass
class Conexion:
    client_id: str
    acceso: str
    refresco: str


def pedir_codigo(http, usuario="lector", client_id=None) -> Codigo:
    client_id = client_id or nueva_app(http)
    verificador, desafio = pkce()
    respuesta = decidir(http, sesion(http, usuario), solicitar(http, client_id, desafio))
    assert respuesta.status_code == 200, respuesta.text
    return Codigo(client_id, parametros(respuesta.json()["redirect_to"])["code"], verificador)


def conectar(http, usuario="lector", client_id=None) -> Conexion:
    pedido = pedir_codigo(http, usuario, client_id)
    respuesta = canjear(http, pedido.client_id, pedido.codigo, pedido.verificador)
    assert respuesta.status_code == 200, respuesta.text
    tokens = respuesta.json()
    return Conexion(pedido.client_id, tokens["access_token"], tokens["refresh_token"])


def enviar(http, token, metodo="tools/list", params=None, **cabeceras):
    if token is not None:
        cabeceras["Authorization"] = f"Bearer {token}"
    return http.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": metodo, "params": params or {}},
        headers={
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": "2025-06-18",
            **cabeceras,
        },
    )


def rpc(http, token, metodo, params=None):
    respuesta = enviar(http, token, metodo, params)
    assert respuesta.status_code == 200, respuesta.text
    return respuesta.json()["result"]


def llamar(http, token, herramienta, args=None):
    return rpc(http, token, "tools/call", {"name": herramienta, "arguments": args or {}})
