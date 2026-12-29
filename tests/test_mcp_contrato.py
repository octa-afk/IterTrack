"""Tests de caja negra del MCP remoto de sólo lectura con OAuth 2.1.

La única fuente sobre el MCP es el contrato `odd/tasks/mcp-oauth.md`. Cada caso
habla por HTTP con un servidor real (uvicorn en un subproceso, sobre un SQLite
en un archivo temporal), como lo haría una aplicación cliente.
"""

from __future__ import annotations

import base64
import hashlib
import importlib
import json
import os
import secrets
import socket
import sqlite3
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest

RAIZ = Path(__file__).resolve().parent.parent

pytestmark = pytest.mark.skipif(
    not (RAIZ / "source" / "models" / "oauth.py").exists(),
    reason="El MCP con OAuth todavía no está implementado (falta source/models/oauth.py)",
)

CLAVE_DE_PRUEBA = "clave-de-prueba-del-contrato-mcp-0123456789"
CONTRASENA = "contrasena-de-prueba-123"
PASADO = "2000-01-01 00:00:00.000000"

LOOPBACK = "http://127.0.0.1:3000/callback"
LOCALHOST = "http://localhost:3000/callback"
WEB = "https://app.example.com/oauth/callback"
PROPIO = "cursor://anysphere.cursor-mcp/oauth/callback"
REDIRECCIONES = [LOOPBACK, LOCALHOST, WEB, PROPIO]

HERRAMIENTAS = {
    "flota_en_vivo",
    "listar_viajes",
    "detalle_viaje",
    "resumen_flota",
    "recorridos",
    "detenciones",
    "excesos_velocidad",
    "alertas_equipos",
}

TABLAS_DE_NEGOCIO = (
    "organizations",
    "users",
    "trucks",
    "tracking_points",
    "ingested_points",
    "rejected_ingest_points",
    "devices",
    "device_assignments",
    "alerts",
    "alert_occurrences",
    "chargers",
    "depots",
    "trips",
    "trip_stops",
    "address_cache",
)


@dataclass(frozen=True)
class Empresa:
    """Datos sembrados de una empresa, con textos que no se confunden entre sí."""

    organizacion_id: int
    nombre: str
    camion_id: int
    patente: str
    viaje_id: int
    direccion: str
    equipo: str
    lat: float
    lng: float

    @property
    def marcas(self) -> list[str]:
        """Textos que sólo pueden salir de los datos de esta empresa."""
        return [
            self.nombre.lower(),
            self.patente.lower(),
            f"{self.lat:.4f}"[:5],
            f"{self.lng:.4f}"[:5],
        ]


AMBAR = Empresa(11, "Ambar", 101, "AMB111", 301, "Calle Ambar 123", "EQUIPO-AMBAR-01",
                -31.4111, -64.1811)
BOREAL = Empresa(22, "Boreal", 201, "BOR111", 401, "Calle Boreal 456", "EQUIPO-BOREAL-01",
                 -33.7777, -61.7777)

# Usuario -> (empresa, rol)
USUARIOS: dict[str, tuple[Empresa, str]] = {
    "ambar_member": (AMBAR, "member"),
    "ambar_admin": (AMBAR, "org_admin"),
    "ambar_apps": (AMBAR, "member"),
    "ambar_baja": (AMBAR, "member"),
    "ambar_sesiones": (AMBAR, "member"),
    "ambar_promovido": (AMBAR, "member"),
    "ambar_demo": (AMBAR, "member"),
    "boreal_member": (BOREAL, "member"),
    "plataforma": (AMBAR, "platform_admin"),
}

# Latitud del camión transferido mientras era de la otra empresa.
LATITUD_ANTERIOR = -28.5555


# --- Siembra -----------------------------------------------------------------


@lru_cache(maxsize=1)
def _hash_de_contrasena() -> str:
    from source.services.auth import hash_password

    return hash_password(CONTRASENA)


def _sembrar(archivo: Path) -> None:
    """Crea las tablas y los datos de las dos empresas en un SQLite propio."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from source import models
    from source.database.database import Base

    importlib.import_module("source.models.oauth")
    engine = create_engine(f"sqlite:///{archivo}")
    Base.metadata.create_all(engine)
    ahora = datetime.now(UTC)
    with Session(engine) as db:
        for empresa in (AMBAR, BOREAL):
            _sembrar_empresa(db, models, empresa, ahora)
        for numero, (usuario, (empresa, rol)) in enumerate(USUARIOS.items(), start=1):
            db.add(
                models.User(
                    id=numero,
                    username=usuario,
                    email=f"{usuario}@example.com",
                    full_name=f"Persona {empresa.nombre} {numero}",
                    hashed_password=_hash_de_contrasena(),
                    organization_id=empresa.organizacion_id,
                    role=rol,
                )
            )
        # Un camión que hoy es de Ambar y antes fue de otra empresa: lo anterior
        # a la transferencia no se le muestra a la nueva.
        db.add(
            models.Truck(
                id=102,
                plate="AMB222",
                organization_id=AMBAR.organizacion_id,
                organization_since=ahora - timedelta(minutes=5),
            )
        )
        for minuto in range(30, 20, -1):
            db.add(
                models.TrackingPoint(
                    truck_id=102,
                    lat=LATITUD_ANTERIOR + minuto * 0.001,
                    long=-58.5555,
                    speed=130,  # sería un exceso: tampoco se tiene que ver
                    heading=0,
                    recorded_at=ahora - timedelta(minutes=minuto),
                )
            )
        db.commit()
    engine.dispose()


def _sembrar_empresa(db: Any, models: Any, empresa: Empresa, ahora: datetime) -> None:
    nombre = empresa.nombre
    marca = nombre.upper()
    org = empresa.organizacion_id
    db.add(
        models.Organization(
            id=org, name=f"{nombre} Cargas", invitation_code=f"INV-{marca}"
        )
    )
    db.add(models.Truck(id=empresa.camion_id, plate=empresa.patente, organization_id=org))
    # En marcha durante 10 minutos (más de 100 m) y detenido durante 8.
    for minuto in range(20, 0, -1):
        andando = minuto > 9
        avance = (20 - max(minuto, 10)) * 0.001
        db.add(
            models.TrackingPoint(
                truck_id=empresa.camion_id,
                lat=empresa.lat - avance / 10,
                long=empresa.lng - avance / 10 if andando else empresa.lng - 0.001,
                speed=40 if andando else 0,
                heading=90,
                recorded_at=ahora - timedelta(minutes=minuto),
            )
        )
    # Un exceso de 20 segundos en plena marcha, entre dos puntos a velocidad normal.
    for segundo in (20, 30, 40):
        db.add(
            models.TrackingPoint(
                truck_id=empresa.camion_id,
                lat=empresa.lat - 0.0005,
                long=empresa.lng - 0.0005,
                speed=120,
                heading=90,
                recorded_at=ahora - timedelta(minutes=15) + timedelta(seconds=segundo),
            )
        )
    db.add(
        models.Charger(
            id=org,
            organization_id=org,
            name=f"Dador {nombre}",
            contact=f"SECRETO-CONTACTO-{marca}",
        )
    )
    db.add(
        models.Depot(
            id=org, organization_id=org, name=f"Deposito {nombre}",
            lat=empresa.lat, lng=empresa.lng,
        )
    )
    db.add(
        models.Trip(
            id=empresa.viaje_id,
            organization_id=org,
            charger_id=org,
            truck_id=empresa.camion_id,
            driver_name=f"CHOFER-{marca}",
            departure_at=ahora - timedelta(minutes=30),
            depot_id=org,
            status="in_progress",
            external_ref=f"SECRETO-REF-{marca}",
            notes=f"SECRETO-NOTA-{marca}",
        )
    )
    db.add(
        models.TripStop(
            id=empresa.viaje_id,
            trip_id=empresa.viaje_id,
            seq=1,
            address=empresa.direccion,
            lat=empresa.lat,
            lng=empresa.lng,
            receiver=f"DESTINATARIO-{marca}",
        )
    )
    db.add(
        models.Device(
            id=org,
            identifier=empresa.equipo,
            token_hash=hashlib.sha256(empresa.equipo.encode()).hexdigest(),
            organization_id=org,
        )
    )
    db.add(models.DeviceAssignment(id=org, device_id=org, truck_id=empresa.camion_id))
    db.add(
        models.RejectedIngestPoint(
            id=org,
            device_id=org,
            assignment_id=org,
            batch_id=f"lote-{org}",
            sequence=1,
            reason="invalid_point",
            raw_payload=f"SECRETO-CRUDO-{marca}",
        )
    )
    db.add(
        models.Alert(
            id=org, organization_id=org, device_id=org, problem_type=f"PROBLEMA-{marca}"
        )
    )
    db.add(models.AlertOccurrence(id=org, alert_id=org, rejected_point_id=org))
    db.flush()


# --- Servidor ----------------------------------------------------------------


def _puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _entorno(archivo: Path, extra: dict[str, str]) -> dict[str, str]:
    """Entorno explícito: no hereda la configuración de quien corre los tests."""
    heredadas = ("PATH", "HOME", "LANG", "LC_ALL", "PYTHONPATH", "TMPDIR", "SYSTEMROOT")
    entorno = {k: os.environ[k] for k in heredadas if k in os.environ}
    entorno.update(
        {
            "DATABASE_URL": f"sqlite:///{archivo}",
            "SECRET_KEY": CLAVE_DE_PRUEBA,
            "DEMO_MODE": "false",
            "ROUTING_PROVIDER": "none",
            "GEOCODER_PROVIDER": "none",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
    )
    # Un `.env` local no debe encender el MCP ni los nombres sin que se pida.
    if (RAIZ / ".env").exists():
        entorno.update({"MCP_PUBLIC_URL": "", "MCP_INCLUDE_NAMES": "false"})
    entorno.update(extra)
    return entorno


def _comando(puerto: int) -> list[str]:
    return [
        sys.executable, "-m", "uvicorn", "source.main:app",
        "--host", "127.0.0.1", "--port", str(puerto),
    ]


@dataclass
class Conexion:
    """Una aplicación conectada: lo que un cliente guarda tras el permiso."""

    usuario: str
    client_id: str
    access: str
    refresh: str
    codigo: str
    verificador: str
    redirect_uri: str


@dataclass
class Servidor:
    base: str
    archivo: Path
    http: httpx.Client
    _sesiones: dict[str, str] = field(default_factory=dict)
    _metadatos: dict[str, Any] | None = None
    _cliente: str | None = None
    autorizaciones: int = 0

    @property
    def recurso(self) -> str:
        return f"{self.base}/mcp"

    # -- base de datos --

    def sql(self, consulta: str, *parametros: Any) -> list[tuple[Any, ...]]:
        conexion = sqlite3.connect(self.archivo, timeout=5)
        try:
            with conexion:
                return conexion.execute(consulta, parametros).fetchall()
        finally:
            conexion.close()

    def foto(self) -> dict[str, list[tuple[Any, ...]]]:
        return {t: self.sql(f"SELECT * FROM {t} ORDER BY id") for t in TABLAS_DE_NEGOCIO}

    def usuario_id(self, usuario: str) -> int:
        return int(self.sql("SELECT id FROM users WHERE username = ?", usuario)[0][0])

    # -- API preexistente --

    def sesion(self, usuario: str) -> dict[str, str]:
        if usuario not in self._sesiones:
            r = self.http.post(
                "/auth/login", data={"username": usuario, "password": CONTRASENA}
            )
            assert r.status_code == 200, r.text
            self._sesiones[usuario] = r.json()["access_token"]
        return _bearer(self._sesiones[usuario])

    # -- OAuth --

    def metadatos(self) -> dict[str, Any]:
        if self._metadatos is None:
            r = self.http.get("/.well-known/oauth-authorization-server")
            assert r.status_code == 200, r.text
            self._metadatos = r.json()
        return self._metadatos

    def ruta(self, nombre: str) -> str:
        """Ruta de un endpoint según los metadatos, sin el origen."""
        url = str(self.metadatos()[nombre])
        assert url.startswith(self.base + "/"), url
        return url.removeprefix(self.base)

    def registrar(self, redirect_uris: Any, **extra: Any) -> httpx.Response:
        cuerpo = {"redirect_uris": redirect_uris, **extra}
        return self.http.post(self.ruta("registration_endpoint"), json=cuerpo)

    def nuevo_cliente(self, redirect_uris: list[str] | None = None, **extra: Any) -> str:
        r = self.registrar(redirect_uris or REDIRECCIONES, **extra)
        assert r.status_code in (200, 201), r.text
        return str(r.json()["client_id"])

    def cliente(self) -> str:
        """Cliente compartido: el registro tiene un tope por hora."""
        if self._cliente is None:
            self._cliente = self.nuevo_cliente(client_name="Cliente de prueba")
        return self._cliente

    def autorizar(self, **parametros: str) -> httpx.Response:
        self.autorizaciones += 1
        return self.http.get(self.ruta("authorization_endpoint"), params=parametros)

    def parametros(self, client_id: str, redirect_uri: str, verificador: str) -> dict[str, str]:
        return {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "code_challenge": _desafio(verificador),
            "code_challenge_method": "S256",
            "state": "estado-de-prueba",
            "resource": self.recurso,
        }

    def solicitud(self, client_id: str | None = None, redirect_uri: str = LOOPBACK) -> str:
        r = self.autorizar(
            **self.parametros(client_id or self.cliente(), redirect_uri, _verificador())
        )
        valor = _solicitud_de(r)
        assert valor, f"sin solicitud: {r.status_code} {r.headers.get('location')} {r.text}"
        return valor

    def consentir(self, usuario: str, solicitud: str, aprobar: bool = True) -> httpx.Response:
        return self.http.post(
            "/oauth/consent",
            json={"solicitud": solicitud, "aprobar": aprobar},
            headers=self.sesion(usuario),
        )

    def codigo(
        self,
        usuario: str,
        client_id: str | None = None,
        redirect_uri: str = LOOPBACK,
    ) -> tuple[str, str, str]:
        """Autoriza y acepta: devuelve (client_id, código, verificador)."""
        client_id = client_id or self.cliente()
        verificador = _verificador()
        r = self.autorizar(**self.parametros(client_id, redirect_uri, verificador))
        solicitud = _solicitud_de(r)
        assert solicitud, f"sin solicitud: {r.status_code} {r.headers.get('location')} {r.text}"
        r = self.consentir(usuario, solicitud)
        assert r.status_code == 200, r.text
        destino = r.json()["redirect_to"]
        assert destino.startswith(redirect_uri), destino
        consulta = parse_qs(urlsplit(destino).query)
        assert consulta["state"] == ["estado-de-prueba"]
        return client_id, consulta["code"][0], verificador

    def token(self, **datos: str) -> httpx.Response:
        return self.http.post(self.ruta("token_endpoint"), data=datos)

    def canjear(
        self,
        client_id: str,
        codigo: str,
        verificador: str,
        redirect_uri: str = LOOPBACK,
        **extra: str,
    ) -> httpx.Response:
        datos = {
            "grant_type": "authorization_code",
            "client_id": client_id,
            "code": codigo,
            "code_verifier": verificador,
            "redirect_uri": redirect_uri,
            **extra,
        }
        return self.token(**datos)

    def refrescar(self, conexion: Conexion, refresh: str | None = None, **extra: str) -> httpx.Response:
        return self.token(
            grant_type="refresh_token",
            client_id=conexion.client_id,
            refresh_token=refresh or conexion.refresh,
            **extra,
        )

    def conectar(
        self,
        usuario: str,
        client_id: str | None = None,
        redirect_uri: str = LOOPBACK,
    ) -> Conexion:
        client_id, codigo, verificador = self.codigo(usuario, client_id, redirect_uri)
        r = self.canjear(client_id, codigo, verificador, redirect_uri, resource=self.recurso)
        assert r.status_code == 200, r.text
        cuerpo = r.json()
        assert cuerpo["token_type"].lower() == "bearer"
        return Conexion(
            usuario, client_id, cuerpo["access_token"], cuerpo["refresh_token"],
            codigo, verificador, redirect_uri,
        )

    def aplicaciones(self, usuario: str) -> list[dict[str, Any]]:
        r = self.http.get("/oauth/applications", headers=self.sesion(usuario))
        assert r.status_code == 200, r.text
        return list(r.json())

    # -- MCP --

    def mcp(self, token: str) -> Mcp:
        cliente = Mcp(self, token)
        cliente.iniciar()
        return cliente

    def estado_mcp(self, token: str | None) -> int:
        """Código HTTP de un `initialize` con ese token."""
        return Mcp(self, token).enviar("initialize", _PARAMETROS_INICIO, 1).status_code


@contextmanager
def _levantar(
    directorio: Path, extra: Callable[[str], dict[str, str]]
) -> Iterator[Servidor]:
    """Arranca uvicorn, espera `/health` y siempre termina el proceso."""
    archivo = directorio / "flota.db"
    _sembrar(archivo)
    puerto = _puerto_libre()
    base = f"http://localhost:{puerto}"
    registro = directorio / "servidor.log"
    with registro.open("w") as salida:
        proceso = subprocess.Popen(
            _comando(puerto),
            cwd=RAIZ,
            env=_entorno(archivo, extra(base)),
            stdout=salida,
            stderr=subprocess.STDOUT,
        )
        http = httpx.Client(base_url=base, timeout=10, trust_env=False)
        try:
            limite = time.monotonic() + 20
            while True:
                try:
                    if http.get("/health", timeout=1).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                if proceso.poll() is not None or time.monotonic() > limite:
                    pytest.fail(f"El servidor no arrancó:\n{registro.read_text()[-4000:]}")
                time.sleep(0.05)
            yield Servidor(base, archivo, http)
        finally:
            http.close()
            proceso.terminate()
            try:
                proceso.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proceso.kill()
                proceso.wait(timeout=5)


def _mcp_encendido(base: str) -> dict[str, str]:
    return {"MCP_PUBLIC_URL": base}


# Autorizaciones por servidor antes de pasar a uno nuevo.
MAX_AUTORIZACIONES = 35


@pytest.fixture(scope="module")
def _reserva(
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[Callable[[], Servidor]]:
    """Entrega el servidor vigente y arranca otro antes de acumular demasiados pedidos.

    Los contadores por IP viven en memoria: con un solo servidor para todo el
    archivo, los casos se frenarían entre sí con `429`.
    """
    abiertos: list[tuple[AbstractContextManager[Servidor], Servidor]] = []

    def vigente() -> Servidor:
        if not abiertos or abiertos[-1][1].autorizaciones >= MAX_AUTORIZACIONES:
            contexto = _levantar(tmp_path_factory.mktemp("principal"), _mcp_encendido)
            abiertos.append((contexto, contexto.__enter__()))
        return abiertos[-1][1]

    yield vigente
    for contexto, _servidor in reversed(abiertos):
        contexto.__exit__(None, None, None)


@pytest.fixture()
def servidor(_reserva: Callable[[], Servidor]) -> Servidor:
    return _reserva()


@pytest.fixture(scope="module")
def servidor_apagado(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Servidor]:
    with _levantar(tmp_path_factory.mktemp("apagado"), lambda _base: {}) as s:
        yield s


@pytest.fixture(scope="module")
def servidor_nombres(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Servidor]:
    """MCP con nombres de personas y cuenta pública de demo."""

    def extra(base: str) -> dict[str, str]:
        return {
            "MCP_PUBLIC_URL": base,
            "MCP_INCLUDE_NAMES": "true",
            "DEMO_MODE": "true",
            "DEMO_USERNAME": "ambar_demo",
            "DEMO_PASSWORD": CONTRASENA,
        }

    with _levantar(tmp_path_factory.mktemp("nombres"), extra) as s:
        yield s


@pytest.fixture(scope="module")
def servidor_registro(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Servidor]:
    """Aparte, para que las pruebas de registro no gasten el tope del principal."""
    with _levantar(tmp_path_factory.mktemp("registro"), _mcp_encendido) as s:
        yield s


# --- Ayudantes del protocolo -------------------------------------------------

_PARAMETROS_INICIO = {
    "protocolVersion": "2025-06-18",
    "capabilities": {},
    "clientInfo": {"name": "contrato", "version": "1"},
}


class Mcp:
    """Cliente mínimo de MCP sobre HTTP transmisible (respuesta JSON o SSE)."""

    def __init__(self, servidor: Servidor, token: str | None) -> None:
        self.servidor = servidor
        self.cabeceras = {"Accept": "application/json, text/event-stream"}
        if token is not None:
            self.cabeceras.update(_bearer(token))
        self._siguiente = 1

    def enviar(self, metodo: str, parametros: Any = None, id_: int | None = None) -> httpx.Response:
        mensaje: dict[str, Any] = {"jsonrpc": "2.0", "method": metodo}
        if parametros is not None:
            mensaje["params"] = parametros
        if id_ is not None:
            mensaje["id"] = id_
        return self.servidor.http.post("/mcp", json=mensaje, headers=self.cabeceras)

    def pedir(self, metodo: str, parametros: Any = None) -> dict[str, Any]:
        self._siguiente += 1
        r = self.enviar(metodo, parametros, self._siguiente)
        assert r.status_code == 200, f"{r.status_code} {r.text}"
        return _mensaje(r, self._siguiente)

    def iniciar(self) -> None:
        r = self.enviar("initialize", _PARAMETROS_INICIO, 1)
        assert r.status_code == 200, f"{r.status_code} {r.text}"
        resultado = _mensaje(r, 1)["result"]
        self.cabeceras["MCP-Protocol-Version"] = resultado["protocolVersion"]
        if "mcp-session-id" in r.headers:
            self.cabeceras["Mcp-Session-Id"] = r.headers["mcp-session-id"]
        r = self.enviar("notifications/initialized")
        assert r.status_code in (200, 202, 204), r.text

    def herramientas(self) -> dict[str, dict[str, Any]]:
        return {t["name"]: t for t in self.pedir("tools/list", {})["result"]["tools"]}

    def llamar(self, nombre: str, argumentos: dict[str, Any] | None = None) -> dict[str, Any]:
        return self.pedir("tools/call", {"name": nombre, "arguments": argumentos or {}})


def _mensaje(r: httpx.Response, id_: int) -> dict[str, Any]:
    if r.headers.get("content-type", "").startswith("text/event-stream"):
        for linea in r.text.splitlines():
            if linea.startswith("data:") and linea[5:].strip():
                dato = json.loads(linea[5:])
                if dato.get("id") == id_:
                    return dict(dato)
        raise AssertionError(f"El flujo SSE no trae la respuesta {id_}: {r.text}")
    return dict(r.json())


def _exito(mensaje: dict[str, Any]) -> bool:
    return "result" in mensaje and not mensaje["result"].get("isError", False)


def _texto(mensaje: dict[str, Any]) -> str:
    return json.dumps(mensaje, ensure_ascii=False)


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _verificador() -> str:
    return secrets.token_urlsafe(48)


def _desafio(verificador: str) -> str:
    resumen = hashlib.sha256(verificador.encode()).digest()
    return base64.urlsafe_b64encode(resumen).decode().rstrip("=")


def _sha(valor: str) -> str:
    return hashlib.sha256(valor.encode()).hexdigest()


def _solicitud_de(r: httpx.Response) -> str | None:
    """`solicitud` de la redirección a la pantalla de permiso, si la hubo."""
    if r.status_code not in (302, 303, 307):
        return None
    destino = urlsplit(r.headers["location"])
    if destino.path != "/autorizar":
        return None
    return parse_qs(destino.query).get("solicitud", [None])[0]


def _error(r: httpx.Response) -> str:
    assert r.status_code in (400, 401), f"{r.status_code} {r.text}"
    cuerpo = r.json()
    assert "access_token" not in cuerpo
    return str(cuerpo.get("error"))


def _referencia(nombre: str, esquema: dict[str, Any]) -> str | None:
    """Qué dato identifica un parámetro, según su nombre y tipo publicados."""
    opciones = [esquema, *esquema.get("anyOf", [])]
    tipos = {o.get("type") for o in opciones}
    if not tipos & {"string", "integer", "number"}:
        return None
    n = nombre.lower()
    if "viaje" in n or "trip" in n or n == "id":
        return "viaje"
    if "patente" in n or "plate" in n:
        return "patente"
    if any(clave in n for clave in ("camion", "camión", "truck", "vehiculo")):
        return "patente" if "string" in tipos and "integer" not in tipos else "camion"
    return None


def _argumentos(
    herramienta: dict[str, Any], empresa: Empresa
) -> list[tuple[str, dict[str, Any]]]:
    """Argumentos que apuntan a los datos de `empresa`, uno por parámetro."""
    propiedades = herramienta["inputSchema"].get("properties", {})
    variantes = []
    for nombre, esquema in propiedades.items():
        clase = _referencia(nombre, esquema)
        if clase is None:
            continue
        valor: Any = {
            "viaje": empresa.viaje_id,
            "camion": empresa.camion_id,
            "patente": empresa.patente,
        }[clase]
        if esquema.get("type") == "string":
            valor = str(valor)
        variantes.append((clase, {nombre: valor}))
    return variantes


def _requeridos(herramienta: dict[str, Any]) -> set[str]:
    return set(herramienta["inputSchema"].get("required", []))


def _barrido(mcp: Mcp, propia: Empresa) -> dict[str, str]:
    """Llama a las ocho herramientas con datos propios y devuelve cada respuesta."""
    salidas = {}
    for nombre, herramienta in mcp.herramientas().items():
        argumentos: dict[str, Any] = {}
        if _requeridos(herramienta):
            for _clase, variante in _argumentos(herramienta, propia):
                argumentos.update(variante)
        respuesta = mcp.llamar(nombre, argumentos)
        assert _exito(respuesta), f"{nombre}: {_texto(respuesta)}"
        salidas[nombre] = _texto(respuesta)
    return salidas


def _sin_rastros(texto: str, ajena: Empresa, pedido: dict[str, Any] | None = None) -> None:
    """Falla si la respuesta trae algo de la otra empresa.

    Lo que se pidió no cuenta: un error puede repetir la patente consultada.
    """
    limpio = texto.lower()
    for valor in (pedido or {}).values():
        limpio = limpio.replace(str(valor).lower(), "")
    halladas = [m for m in ajena.marcas if m in limpio]
    assert not halladas, f"Se filtró {halladas} en: {texto[:1500]}"


# --- 1. Apagado y configuración ----------------------------------------------


@pytest.mark.parametrize(
    ("metodo", "ruta"),
    [
        ("GET", "/mcp"),
        ("POST", "/mcp"),
        ("POST", "/oauth/register"),
        ("GET", "/oauth/authorize"),
        ("POST", "/oauth/token"),
        ("GET", "/oauth/consent?solicitud=x"),
        ("POST", "/oauth/consent"),
        ("GET", "/oauth/applications"),
        ("DELETE", "/oauth/applications/1"),
        ("GET", "/.well-known/oauth-authorization-server"),
        ("GET", "/.well-known/oauth-protected-resource"),
        ("GET", "/.well-known/oauth-protected-resource/mcp"),
    ],
)
@pytest.mark.parametrize("con_sesion", [False, True], ids=["anonimo", "con_sesion"])
def test_apagado_todo_responde_404(
    servidor_apagado: Servidor, metodo: str, ruta: str, con_sesion: bool
) -> None:
    cabeceras = servidor_apagado.sesion("ambar_member") if con_sesion else {}
    r = servidor_apagado.http.request(metodo, ruta, headers=cabeceras, json={})
    assert r.status_code == 404, r.text


def test_apagado_config_lo_informa(servidor_apagado: Servidor) -> None:
    r = servidor_apagado.http.get("/config")
    assert r.json()["mcp"] == {"enabled": False, "url": None}


@pytest.mark.parametrize(
    "url",
    [
        "http://flota.example.com",
        "https://flota.example.com/api",
        "https://flota.example.com/mcp",
        "ftp://flota.example.com",
        "flota.example.com",
    ],
)
def test_url_publica_invalida_impide_arrancar(tmp_path: Path, url: str) -> None:
    proceso = subprocess.Popen(
        _comando(_puerto_libre()),
        cwd=RAIZ,
        env=_entorno(tmp_path / "vacia.db", {"MCP_PUBLIC_URL": url}),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        try:
            codigo = proceso.wait(timeout=8)
        except subprocess.TimeoutExpired:
            pytest.fail(f"El servidor siguió en pie con MCP_PUBLIC_URL={url}")
        assert codigo != 0
    finally:
        if proceso.poll() is None:
            proceso.terminate()
            proceso.wait(timeout=5)


def test_origen_https_arranca_y_es_el_emisor(tmp_path: Path) -> None:
    origen = "https://flota.example.com"
    with _levantar(tmp_path, lambda _base: {"MCP_PUBLIC_URL": origen}) as s:
        metadatos = s.http.get("/.well-known/oauth-authorization-server").json()
        assert metadatos["issuer"].rstrip("/") == origen
        for nombre in ("authorization_endpoint", "token_endpoint", "registration_endpoint"):
            assert metadatos[nombre].startswith(f"{origen}/oauth/")


# --- 2. Metadatos y acceso sin token -----------------------------------------


def test_metadatos_del_servidor_de_autorizacion(servidor: Servidor) -> None:
    m = servidor.metadatos()
    assert m["issuer"].rstrip("/") == servidor.base
    for nombre in ("authorization_endpoint", "token_endpoint", "registration_endpoint"):
        assert m[nombre].startswith(f"{servidor.base}/oauth/"), nombre
    assert m["code_challenge_methods_supported"] == ["S256"]
    assert "none" in m["token_endpoint_auth_methods_supported"]
    assert "code" in m["response_types_supported"]
    assert {"authorization_code", "refresh_token"} <= set(m["grant_types_supported"])


def test_metadatos_del_recurso_protegido(servidor: Servidor) -> None:
    desafio = Mcp(servidor, None).enviar("initialize", _PARAMETROS_INICIO, 1)
    cabecera = desafio.headers.get("www-authenticate", "")
    candidatas = [
        "/.well-known/oauth-protected-resource/mcp",
        "/.well-known/oauth-protected-resource",
    ]
    if 'resource_metadata="' in cabecera:
        anunciada = cabecera.split('resource_metadata="')[1].split('"')[0]
        candidatas = [anunciada.removeprefix(servidor.base)]
    respuestas = [servidor.http.get(ruta) for ruta in candidatas]
    validas = [r.json() for r in respuestas if r.status_code == 200]
    assert validas, f"sin metadatos en {candidatas}"
    assert validas[0]["resource"] == servidor.recurso
    assert servidor.metadatos()["issuer"] in validas[0]["authorization_servers"]


def test_config_encendido(servidor: Servidor) -> None:
    mcp = servidor.http.get("/config").json()["mcp"]
    assert set(mcp) == {"enabled", "url"}
    assert mcp["enabled"] is True
    assert mcp["url"].startswith(servidor.base)


@pytest.mark.parametrize(
    "cabeceras",
    [
        {},
        {"Authorization": "Bearer basura"},
        {"Authorization": "Bearer " + "a" * 500},
        {"Authorization": "Basic YW1iYXI6eA=="},
    ],
    ids=["sin_token", "basura", "largo", "basic"],
)
def test_mcp_sin_credencial_valida_da_401(
    servidor: Servidor, cabeceras: dict[str, str]
) -> None:
    mensaje = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    r = servidor.http.post(
        "/mcp",
        json=mensaje,
        headers={"Accept": "application/json, text/event-stream", **cabeceras},
    )
    assert r.status_code == 401, r.text


def test_mcp_no_acepta_el_token_en_la_url(servidor: Servidor) -> None:
    conexion = servidor.conectar("ambar_member")
    r = servidor.http.post(
        "/mcp",
        params={"access_token": conexion.access},
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": _PARAMETROS_INICIO},
        headers={"Accept": "application/json, text/event-stream"},
    )
    assert r.status_code == 401, r.text


# --- 3. Aislamiento entre empresas -------------------------------------------

_PARES = [
    ("ambar_member", AMBAR, BOREAL),
    ("ambar_admin", AMBAR, BOREAL),
    ("boreal_member", BOREAL, AMBAR),
]


@pytest.mark.parametrize(("usuario", "propia", "ajena"), _PARES, ids=[p[0] for p in _PARES])
def test_cada_empresa_ve_lo_suyo_y_nada_ajeno(
    servidor: Servidor, usuario: str, propia: Empresa, ajena: Empresa
) -> None:
    mcp = servidor.mcp(servidor.conectar(usuario).access)
    salidas = _barrido(mcp, propia)

    for nombre, texto in salidas.items():
        _sin_rastros(texto, ajena)
        assert f"{LATITUD_ANTERIOR}"[:5] not in texto, f"{nombre}: historial de otra empresa"
    # Sin esto el test pasaría con respuestas vacías.
    for nombre in (
        "flota_en_vivo", "resumen_flota", "recorridos", "detenciones", "excesos_velocidad",
    ):
        assert propia.patente in salidas[nombre], f"{nombre}: {salidas[nombre][:800]}"
    assert propia.direccion in salidas["detalle_viaje"]
    assert propia.nombre in salidas["listar_viajes"]
    assert propia.nombre.upper() in salidas["alertas_equipos"]


@pytest.mark.parametrize(("usuario", "propia", "ajena"), _PARES, ids=[p[0] for p in _PARES])
def test_pedir_patente_o_viaje_ajeno_no_entrega_nada(
    servidor: Servidor, usuario: str, propia: Empresa, ajena: Empresa
) -> None:
    mcp = servidor.mcp(servidor.conectar(usuario).access)
    herramientas = mcp.herramientas()
    clases: set[str] = set()
    for nombre, herramienta in herramientas.items():
        for clase, argumentos in _argumentos(herramienta, ajena):
            clases.add(clase)
            _sin_rastros(_texto(mcp.llamar(nombre, argumentos)), ajena, argumentos)
    assert "viaje" in clases, "ninguna herramienta recibe el viaje"
    assert clases & {"patente", "camion"}, "ninguna herramienta recibe el camión"

    # Control: con los mismos parámetros y datos propios sí responde.
    for nombre, herramienta in herramientas.items():
        for clase, argumentos in _argumentos(herramienta, propia):
            respuesta = mcp.llamar(nombre, argumentos)
            esperado = propia.direccion if nombre == "detalle_viaje" else propia.nombre
            assert _exito(respuesta), f"{nombre}({argumentos}): {_texto(respuesta)}"
            if nombre == "detalle_viaje":
                assert esperado in _texto(respuesta)
            elif clase == "patente":
                assert propia.patente in _texto(respuesta), f"{nombre}: {_texto(respuesta)}"


def test_reusar_la_sesion_mcp_de_otra_persona_no_entrega_sus_datos(
    servidor: Servidor,
) -> None:
    de_ambar = servidor.mcp(servidor.conectar("ambar_member").access)
    intruso = Mcp(servidor, servidor.conectar("boreal_member").access)
    for cabecera in ("Mcp-Session-Id", "MCP-Protocol-Version"):
        if cabecera in de_ambar.cabeceras:
            intruso.cabeceras[cabecera] = de_ambar.cabeceras[cabecera]
    r = intruso.enviar("tools/call", {"name": "flota_en_vivo", "arguments": {}}, 7)
    _sin_rastros(r.text, AMBAR)


def test_llamadas_simultaneas_no_cruzan_empresas(tmp_path: Path) -> None:
    with _levantar(tmp_path, _mcp_encendido) as s:
        clientes = [
            (s.mcp(s.conectar("ambar_member").access), AMBAR, BOREAL),
            (s.mcp(s.conectar("boreal_member").access), BOREAL, AMBAR),
        ]

        def pedir(numero: int) -> tuple[str, Empresa, Empresa]:
            mcp, propia, ajena = clientes[numero % 2]
            r = mcp.enviar(
                "tools/call", {"name": "flota_en_vivo", "arguments": {}}, 100 + numero
            )
            assert r.status_code == 200, r.text
            return r.text, propia, ajena

        with ThreadPoolExecutor(max_workers=20) as hilos:
            for texto, propia, ajena in hilos.map(pedir, range(20)):
                assert propia.patente in texto, texto[:800]
                _sin_rastros(texto, ajena)


# --- 4. Sólo lectura ---------------------------------------------------------


def test_publica_exactamente_las_ocho_herramientas_de_lectura(servidor: Servidor) -> None:
    herramientas = servidor.mcp(servidor.conectar("ambar_member").access).herramientas()
    assert set(herramientas) == HERRAMIENTAS
    for nombre, herramienta in herramientas.items():
        anotaciones = herramienta.get("annotations") or {}
        assert anotaciones.get("readOnlyHint") is True, nombre
        assert anotaciones.get("destructiveHint") is not True, nombre


def test_llamar_a_todas_no_cambia_los_datos(servidor: Servidor) -> None:
    mcp = servidor.mcp(servidor.conectar("ambar_admin").access)
    antes = servidor.foto()
    _barrido(mcp, AMBAR)
    assert servidor.foto() == antes


@pytest.mark.parametrize(
    ("metodo", "ruta", "cuerpo"),
    [
        ("POST", "/trucks", {"plate": "NUEVA01"}),
        ("PATCH", "/organizations/11/settings", {"speed_limit_kmh": 80}),
        ("PATCH", "/auth/me", {"full_name": "Otro Nombre"}),
        ("POST", "/auth/me/sessions/revoke", None),
        ("DELETE", "/trips/301", None),
        ("POST", "/oauth/consent", {"solicitud": "x", "aprobar": True}),
    ],
)
def test_el_jwt_interno_de_solo_lectura_no_puede_escribir(
    servidor: Servidor, metodo: str, ruta: str, cuerpo: dict[str, Any] | None
) -> None:
    token = jwt.encode(
        {
            "sub": "ambar_admin",
            "ver": 0,
            "solo_lectura": True,
            "exp": datetime.now(UTC) + timedelta(seconds=60),
        },
        CLAVE_DE_PRUEBA,
        algorithm="HS256",
    )
    antes = servidor.foto()
    assert servidor.http.get("/trucks", headers=_bearer(token)).status_code == 200
    r = servidor.http.request(metodo, ruta, json=cuerpo, headers=_bearer(token))
    assert r.status_code == 403, r.text
    assert servidor.foto() == antes


def test_tope_de_sesenta_llamadas_por_minuto_por_permiso(servidor: Servidor) -> None:
    mcp = servidor.mcp(servidor.conectar("ambar_member").access)
    for numero in range(60):
        respuesta = mcp.llamar("alertas_equipos")
        assert _exito(respuesta), f"llamada {numero + 1}: {_texto(respuesta)}"
    r = mcp.enviar("tools/call", {"name": "alertas_equipos", "arguments": {}}, 999)
    if r.status_code == 200:
        excedida = _mensaje(r, 999)
        assert not _exito(excedida), _texto(excedida)
        assert "PROBLEMA-AMBAR" not in _texto(excedida)
    else:
        assert r.status_code == 429, r.text
    # El tope es por permiso: otra conexión de la misma persona sigue funcionando.
    otra = servidor.mcp(servidor.conectar("ambar_member").access)
    assert _exito(otra.llamar("alertas_equipos"))


# --- 5. Datos reservados -----------------------------------------------------


@pytest.mark.parametrize("usuario", ["ambar_member", "ambar_admin"])
def test_reservados_y_nombres_no_salen_por_defecto(servidor: Servidor, usuario: str) -> None:
    salidas = _barrido(servidor.mcp(servidor.conectar(usuario).access), AMBAR)
    assert AMBAR.direccion in salidas["detalle_viaje"]
    for nombre, texto in salidas.items():
        for prohibido in ("SECRETO-", "CHOFER-", "DESTINATARIO-"):
            assert prohibido not in texto, f"{nombre} expone {prohibido}"


def test_con_nombres_salen_chofer_y_destinatario_pero_no_lo_reservado(
    servidor_nombres: Servidor,
) -> None:
    mcp = servidor_nombres.mcp(servidor_nombres.conectar("ambar_member").access)
    salidas = _barrido(mcp, AMBAR)
    viajes = salidas["listar_viajes"] + salidas["detalle_viaje"]
    assert "CHOFER-AMBAR" in viajes
    assert "DESTINATARIO-AMBAR" in viajes
    for nombre, texto in salidas.items():
        assert "SECRETO-" not in texto, nombre


# --- 6. Separación de credenciales -------------------------------------------


def test_el_jwt_de_sesion_no_sirve_en_mcp(servidor: Servidor) -> None:
    sesion = servidor.sesion("ambar_member")["Authorization"].split()[1]
    assert servidor.estado_mcp(sesion) == 401


@pytest.mark.parametrize("ruta", ["/auth/me", "/trucks", "/trucks/live", "/trips",
                                  "/alerts", "/reports/summary", "/oauth/applications"])
def test_los_tokens_oauth_no_sirven_en_la_api(servidor: Servidor, ruta: str) -> None:
    conexion = servidor.conectar("ambar_member")
    for token in (conexion.access, conexion.refresh):
        r = servidor.http.get(ruta, headers=_bearer(token))
        assert r.status_code == 401, f"{ruta}: {r.status_code} {r.text}"


def test_el_refresh_no_sirve_en_mcp_ni_el_access_para_refrescar(servidor: Servidor) -> None:
    conexion = servidor.conectar("ambar_member")
    assert servidor.estado_mcp(conexion.refresh) == 401
    assert _error(servidor.refrescar(conexion, conexion.access)) == "invalid_grant"


def test_los_tokens_son_opacos_y_se_guardan_como_hash(servidor: Servidor) -> None:
    conexion = servidor.conectar("ambar_member")
    contenido = servidor.archivo.read_bytes()
    for secreto in (conexion.access, conexion.refresh, conexion.codigo):
        assert secreto.encode() not in contenido
    for token in (conexion.access, conexion.refresh):
        with pytest.raises(jwt.DecodeError):
            jwt.get_unverified_header(token)
        assert servidor.sql("SELECT 1 FROM oauth_tokens WHERE token_hash = ?", _sha(token))
    assert servidor.sql(
        "SELECT 1 FROM oauth_codes WHERE code_hash = ?", _sha(conexion.codigo)
    )


def test_la_solicitud_no_sirve_como_sesion(servidor: Servidor) -> None:
    solicitud = servidor.solicitud()
    claims = jwt.decode(solicitud, options={"verify_signature": False})
    assert "sub" not in claims
    assert claims["aud"]
    assert 0 < claims["exp"] - time.time() <= 601
    for ruta in ("/auth/me", "/trucks", "/oauth/applications"):
        r = servidor.http.get(ruta, headers=_bearer(solicitud))
        assert r.status_code == 401, f"{ruta}: {r.text}"
    assert servidor.estado_mcp(solicitud) == 401


@pytest.mark.parametrize("caso", ["basura", "firma_ajena", "sesion"])
def test_solicitud_invalida_da_400(servidor: Servidor, caso: str) -> None:
    solicitud = "no-es-un-jwt"
    if caso == "firma_ajena":
        claims = jwt.decode(servidor.solicitud(), options={"verify_signature": False})
        solicitud = jwt.encode(claims, "otra-clave-" * 5, algorithm="HS256")
    elif caso == "sesion":
        solicitud = servidor.sesion("ambar_member")["Authorization"].split()[1]
    r = servidor.http.get(
        "/oauth/consent",
        params={"solicitud": solicitud},
        headers=servidor.sesion("ambar_member"),
    )
    assert r.status_code == 400, r.text
    assert servidor.consentir("ambar_member", solicitud).status_code == 400


def test_el_consentimiento_exige_sesion(servidor: Servidor) -> None:
    solicitud = servidor.solicitud()
    access = servidor.conectar("ambar_member").access
    for cabeceras in ({}, _bearer(access), _bearer(solicitud)):
        r = servidor.http.get(
            "/oauth/consent", params={"solicitud": solicitud}, headers=cabeceras
        )
        assert r.status_code == 401, r.text
        r = servidor.http.post(
            "/oauth/consent",
            json={"solicitud": solicitud, "aprobar": True},
            headers=cabeceras,
        )
        assert r.status_code == 401, r.text


# --- 7. Roles y pantalla de permiso ------------------------------------------


@pytest.mark.parametrize("usuario", ["ambar_member", "ambar_admin"])
def test_integrantes_de_la_empresa_pueden_conectar(servidor: Servidor, usuario: str) -> None:
    mcp = servidor.mcp(servidor.conectar(usuario).access)
    assert AMBAR.patente in _texto(mcp.llamar("flota_en_vivo"))


def test_el_administrador_de_plataforma_no_puede_conectar(servidor: Servidor) -> None:
    solicitud = servidor.solicitud()
    r = servidor.http.get(
        "/oauth/consent",
        params={"solicitud": solicitud},
        headers=servidor.sesion("plataforma"),
    )
    assert r.status_code == 403, r.text
    r = servidor.consentir("plataforma", solicitud)
    assert r.status_code == 403, r.text
    assert "redirect_to" not in r.json()


@pytest.mark.parametrize(
    ("redirect_uri", "retorno"),
    [
        (WEB, "app.example.com"),
        (LOOPBACK, "esta computadora"),
        (LOCALHOST, "esta computadora"),
        (PROPIO, "cursor://anysphere.cursor-mcp"),
    ],
    ids=["web", "loopback", "localhost", "esquema_propio"],
)
def test_la_pantalla_de_permiso_dice_quien_pide_y_a_donde_vuelve(
    servidor: Servidor, redirect_uri: str, retorno: str
) -> None:
    r = servidor.http.get(
        "/oauth/consent",
        params={"solicitud": servidor.solicitud(redirect_uri=redirect_uri)},
        headers=servidor.sesion("ambar_member"),
    )
    assert r.status_code == 200, r.text
    cuerpo = r.json()
    assert set(cuerpo) == {"client_name", "redirect_host", "username", "full_name", "organization"}
    assert cuerpo["client_name"] == "Cliente de prueba"
    assert cuerpo["redirect_host"] == retorno
    assert cuerpo["username"] == "ambar_member"
    assert "Ambar Cargas" in json.dumps(cuerpo["organization"])


def test_rechazar_el_permiso_devuelve_access_denied(servidor: Servidor) -> None:
    client_id = servidor.nuevo_cliente(client_name="Cliente rechazado")
    solicitud = servidor.solicitud(client_id, WEB)
    r = servidor.consentir("ambar_member", solicitud, aprobar=False)
    assert r.status_code == 200, r.text
    destino = r.json()["redirect_to"]
    assert destino.startswith(WEB)
    consulta = parse_qs(urlsplit(destino).query)
    assert consulta["error"] == ["access_denied"]
    assert consulta["state"] == ["estado-de-prueba"]
    assert "code" not in consulta
    nombres = {a["client_name"] for a in servidor.aplicaciones("ambar_member")}
    assert "Cliente rechazado" not in nombres


# --- 8. PKCE, códigos y redirecciones ----------------------------------------


@pytest.mark.parametrize(
    "cambios",
    [
        {"code_challenge_method": "plain"},
        {"code_challenge": None},
        {"code_challenge": None, "code_challenge_method": None},
        {"response_type": "token"},
    ],
    ids=["plain", "sin_desafio", "sin_pkce", "implicito"],
)
def test_authorize_exige_codigo_con_pkce_s256(
    servidor: Servidor, cambios: dict[str, str | None]
) -> None:
    base = servidor.parametros(servidor.cliente(), LOOPBACK, _verificador())
    parametros = {k: v for k, v in {**base, **cambios}.items() if v is not None}
    r = servidor.autorizar(**parametros)
    assert r.status_code < 500, r.text
    assert _solicitud_de(r) is None
    assert "code=" not in r.headers.get("location", "")


def test_omitir_el_metodo_no_habilita_plain(servidor: Servidor) -> None:
    """El contrato sólo admite S256: el desafío nunca sirve como verificador."""
    verificador = _verificador()
    parametros = servidor.parametros(servidor.cliente(), LOOPBACK, verificador)
    del parametros["code_challenge_method"]
    solicitud = _solicitud_de(servidor.autorizar(**parametros))
    if solicitud is None:
        return  # Rechazar el pedido también cumple.
    destino = servidor.consentir("ambar_member", solicitud).json()["redirect_to"]
    codigo = parse_qs(urlsplit(destino).query)["code"][0]
    r = servidor.canjear(servidor.cliente(), codigo, parametros["code_challenge"])
    assert _error(r) == "invalid_grant"


@pytest.mark.parametrize("verificador", ["x" * 64, None], ids=["incorrecto", "ausente"])
def test_token_exige_el_verificador_correcto(
    servidor: Servidor, verificador: str | None
) -> None:
    client_id, codigo, _ = servidor.codigo("ambar_member")
    datos = {
        "grant_type": "authorization_code",
        "client_id": client_id,
        "code": codigo,
        "redirect_uri": LOOPBACK,
    }
    if verificador is not None:
        datos["code_verifier"] = verificador
    error = _error(servidor.token(**datos))
    assert error in ({"invalid_grant"} if verificador else {"invalid_grant", "invalid_request"})


@pytest.mark.parametrize("cambio", ["cliente", "redirect_uri"])
def test_el_codigo_queda_atado_al_cliente_y_a_la_redireccion(
    servidor: Servidor, cambio: str
) -> None:
    client_id, codigo, verificador = servidor.codigo("ambar_member")
    redirect_uri = LOOPBACK
    if cambio == "cliente":
        client_id = servidor.nuevo_cliente()
    else:
        redirect_uri = WEB
    r = servidor.canjear(client_id, codigo, verificador, redirect_uri)
    assert _error(r) in {"invalid_grant", "invalid_client", "invalid_request"}


def test_reusar_el_codigo_revoca_el_permiso(servidor: Servidor) -> None:
    conexion = servidor.conectar("ambar_member")
    mcp = servidor.mcp(conexion.access)
    r = servidor.canjear(conexion.client_id, conexion.codigo, conexion.verificador)
    assert _error(r) == "invalid_grant"
    assert mcp.enviar("tools/list", {}, 9).status_code == 401
    assert servidor.estado_mcp(conexion.access) == 401
    assert _error(servidor.refrescar(conexion)) == "invalid_grant"


def test_el_codigo_vencido_no_se_canjea(servidor: Servidor) -> None:
    client_id, codigo, verificador = servidor.codigo("ambar_member")
    vence = servidor.sql(
        "SELECT expires_at FROM oauth_codes WHERE code_hash = ?", _sha(codigo)
    )[0][0]
    restante = datetime.fromisoformat(vence).replace(tzinfo=UTC) - datetime.now(UTC)
    assert timedelta(0) < restante <= timedelta(seconds=61)
    servidor.sql(
        "UPDATE oauth_codes SET expires_at = ? WHERE code_hash = ?", PASADO, _sha(codigo)
    )
    assert _error(servidor.canjear(client_id, codigo, verificador)) == "invalid_grant"


def test_canjes_simultaneos_del_mismo_codigo_entregan_uno_solo(servidor: Servidor) -> None:
    client_id, codigo, verificador = servidor.codigo("ambar_member")
    with ThreadPoolExecutor(max_workers=6) as hilos:
        estados = sorted(
            r.status_code
            for r in hilos.map(
                lambda _: servidor.canjear(client_id, codigo, verificador), range(6)
            )
        )
    assert estados == [200, 400, 400, 400, 400, 400]


@pytest.mark.parametrize(
    "redirect_uri",
    [
        "https://malo.example.org/callback",
        "https://app.example.com/otra",
        "https://app.example.com:8443/oauth/callback",
        "https://app.example.com/oauth/callback?extra=1",
        "https://sub.app.example.com/oauth/callback",
        "http://app.example.com/oauth/callback",
        "http://127.0.0.1:3000/otra",
        "http://127.0.0.1.malo.example/callback",
        "cursor://otro-host/oauth/callback",
    ],
)
def test_no_redirige_a_una_direccion_no_registrada(
    servidor: Servidor, redirect_uri: str
) -> None:
    r = servidor.autorizar(
        **servidor.parametros(servidor.cliente(), redirect_uri, _verificador())
    )
    assert r.status_code < 500, r.text
    assert _solicitud_de(r) is None
    assert not r.headers.get("location", "").startswith(redirect_uri)


def test_cliente_desconocido_no_redirige(servidor: Servidor) -> None:
    r = servidor.autorizar(**servidor.parametros("no-existe", WEB, _verificador()))
    assert 400 <= r.status_code < 500, r.text
    assert "location" not in r.headers


@pytest.mark.parametrize(
    "redirect_uri",
    ["http://127.0.0.1:51234/callback", "http://localhost:51234/callback"],
)
def test_en_loopback_el_puerto_puede_variar(servidor: Servidor, redirect_uri: str) -> None:
    conexion = servidor.conectar("ambar_member", redirect_uri=redirect_uri)
    assert servidor.estado_mcp(conexion.access) == 200


def test_con_una_sola_redireccion_se_puede_omitir(servidor: Servidor) -> None:
    client_id = servidor.nuevo_cliente([WEB])
    verificador = _verificador()
    parametros = servidor.parametros(client_id, WEB, verificador)
    del parametros["redirect_uri"]
    del parametros["resource"]
    solicitud = _solicitud_de(servidor.autorizar(**parametros))
    assert solicitud
    destino = servidor.consentir("ambar_member", solicitud).json()["redirect_to"]
    assert destino.startswith(WEB)
    r = servidor.token(
        grant_type="authorization_code",
        client_id=client_id,
        code=parse_qs(urlsplit(destino).query)["code"][0],
        code_verifier=verificador,
    )
    assert r.status_code == 200, r.text
    # Sin `resource` vale el del MCP.
    assert servidor.estado_mcp(r.json()["access_token"]) == 200


# --- 9. Refresh y resource ---------------------------------------------------


def test_refresh_rota_y_el_reuso_inmediato_no_revoca(servidor: Servidor) -> None:
    conexion = servidor.conectar("ambar_member")
    r = servidor.refrescar(conexion, resource=servidor.recurso)
    assert r.status_code == 200, r.text
    nuevo = r.json()
    assert nuevo["refresh_token"] != conexion.refresh
    assert nuevo["access_token"] != conexion.access
    assert servidor.estado_mcp(nuevo["access_token"]) == 200

    assert _error(servidor.refrescar(conexion)) == "invalid_grant"
    assert servidor.estado_mcp(nuevo["access_token"]) == 200
    assert servidor.refrescar(conexion, nuevo["refresh_token"]).status_code == 200


def test_reusar_un_refresh_pasada_la_ventana_revoca(servidor: Servidor) -> None:
    conexion = servidor.conectar("ambar_member")
    nuevo = servidor.refrescar(conexion).json()
    servidor.sql(
        "UPDATE oauth_tokens SET used_at = ? WHERE token_hash = ?",
        PASADO,
        _sha(conexion.refresh),
    )
    assert _error(servidor.refrescar(conexion)) == "invalid_grant"
    assert servidor.estado_mcp(nuevo["access_token"]) == 401
    assert _error(servidor.refrescar(conexion, nuevo["refresh_token"])) == "invalid_grant"


def test_refrescos_simultaneos_rotan_una_sola_vez(servidor: Servidor) -> None:
    conexion = servidor.conectar("ambar_member")
    with ThreadPoolExecutor(max_workers=6) as hilos:
        respuestas = list(hilos.map(lambda _: servidor.refrescar(conexion), range(6)))
    assert sorted(r.status_code for r in respuestas) == [200, 400, 400, 400, 400, 400]
    ganadora = next(r for r in respuestas if r.status_code == 200)
    assert servidor.estado_mcp(ganadora.json()["access_token"]) == 200


def test_otro_cliente_no_puede_usar_el_refresh(servidor: Servidor) -> None:
    conexion = servidor.conectar("ambar_member")
    r = servidor.token(
        grant_type="refresh_token",
        client_id=servidor.nuevo_cliente(),
        refresh_token=conexion.refresh,
    )
    assert _error(r) in {"invalid_grant", "invalid_client"}


@pytest.mark.parametrize(("tipo", "duracion"), [("access", 3600), ("refresh", 30 * 86400)])
def test_vigencia_y_vencimiento_de_los_tokens(
    servidor: Servidor, tipo: str, duracion: int
) -> None:
    conexion = servidor.conectar("ambar_member")
    token = conexion.access if tipo == "access" else conexion.refresh
    fila = servidor.sql(
        "SELECT kind, expires_at FROM oauth_tokens WHERE token_hash = ?", _sha(token)
    )[0]
    assert fila[0] == tipo
    restante = datetime.fromisoformat(fila[1]).replace(tzinfo=UTC) - datetime.now(UTC)
    assert duracion - 60 < restante.total_seconds() <= duracion + 1
    servidor.sql(
        "UPDATE oauth_tokens SET expires_at = ? WHERE token_hash = ?", PASADO, _sha(token)
    )
    if tipo == "access":
        assert servidor.estado_mcp(token) == 401
    else:
        assert _error(servidor.refrescar(conexion)) == "invalid_grant"


@pytest.mark.parametrize("recurso", ["https://otro.example.com/mcp", "{base}", "{base}/otra"])
def test_resource_ajeno_es_invalid_target(servidor: Servidor, recurso: str) -> None:
    recurso = recurso.format(base=servidor.base)
    parametros = servidor.parametros(servidor.cliente(), LOOPBACK, _verificador())
    r = servidor.autorizar(**{**parametros, "resource": recurso})
    assert _solicitud_de(r) is None
    assert "invalid_target" in r.headers.get("location", "") + r.text

    client_id, codigo, verificador = servidor.codigo("ambar_member")
    r = servidor.canjear(client_id, codigo, verificador, resource=recurso)
    assert _error(r) == "invalid_target"

    conexion = servidor.conectar("ambar_member")
    assert _error(servidor.refrescar(conexion, resource=recurso)) == "invalid_target"


# --- 10. Cortes inmediatos y aplicaciones ------------------------------------


def _esta_cortada(servidor: Servidor, conexion: Conexion, mcp: Mcp) -> None:
    """En el pedido siguiente ni la sesión abierta ni una nueva funcionan."""
    r = mcp.enviar("tools/call", {"name": "flota_en_vivo", "arguments": {}}, 50)
    assert r.status_code in (401, 403), r.text
    assert servidor.estado_mcp(conexion.access) in (401, 403)
    renovado = servidor.refrescar(conexion)
    if renovado.status_code == 200:
        assert servidor.estado_mcp(renovado.json()["access_token"]) in (401, 403)


def test_listado_de_aplicaciones(servidor: Servidor) -> None:
    for nombre in ("Primera", "Segunda"):
        servidor.conectar("ambar_apps", servidor.nuevo_cliente(client_name=nombre))
    aplicaciones = servidor.aplicaciones("ambar_apps")
    assert [a["client_name"] for a in aplicaciones] == ["Segunda", "Primera"]
    for aplicacion in aplicaciones:
        assert set(aplicacion) == {"id", "client_name", "connected_at", "last_used_at"}
        assert aplicacion["connected_at"]


def test_revocar_la_aplicacion_corta_en_el_acto(servidor: Servidor) -> None:
    client_id = servidor.nuevo_cliente(client_name="Para revocar")
    conexion = servidor.conectar("ambar_member", client_id)
    mcp = servidor.mcp(conexion.access)
    otra = servidor.conectar("ambar_member")
    identificador = next(
        a["id"] for a in servidor.aplicaciones("ambar_member")
        if a["client_name"] == "Para revocar"
    )
    r = servidor.http.delete(
        f"/oauth/applications/{identificador}", headers=servidor.sesion("ambar_member")
    )
    assert r.status_code == 204, r.text
    _esta_cortada(servidor, conexion, mcp)
    assert _error(servidor.refrescar(conexion)) == "invalid_grant"
    assert identificador not in {a["id"] for a in servidor.aplicaciones("ambar_member")}
    assert servidor.estado_mcp(otra.access) == 200


@pytest.mark.parametrize("intruso", ["boreal_member", "ambar_admin"])
def test_no_se_ven_ni_se_borran_aplicaciones_ajenas(
    servidor: Servidor, intruso: str
) -> None:
    client_id = servidor.nuevo_cliente(client_name=f"Ajena a {intruso}")
    conexion = servidor.conectar("ambar_member", client_id)
    identificador = next(
        a["id"] for a in servidor.aplicaciones("ambar_member")
        if a["client_name"] == f"Ajena a {intruso}"
    )
    assert identificador not in {a["id"] for a in servidor.aplicaciones(intruso)}
    r = servidor.http.delete(
        f"/oauth/applications/{identificador}", headers=servidor.sesion(intruso)
    )
    assert r.status_code == 404, r.text
    assert servidor.estado_mcp(conexion.access) == 200


def test_deshabilitar_al_usuario_corta_en_el_acto(servidor: Servidor) -> None:
    conexion = servidor.conectar("ambar_baja")
    mcp = servidor.mcp(conexion.access)
    r = servidor.http.patch(
        f"/organizations/{AMBAR.organizacion_id}/members/{servidor.usuario_id('ambar_baja')}",
        json={"disabled": True},
        headers=servidor.sesion("ambar_admin"),
    )
    assert r.status_code == 200, r.text
    _esta_cortada(servidor, conexion, mcp)


def test_cerrar_sesion_en_todos_los_dispositivos_desconecta(servidor: Servidor) -> None:
    conexion = servidor.conectar("ambar_sesiones")
    mcp = servidor.mcp(conexion.access)
    r = servidor.http.post(
        "/auth/me/sessions/revoke", headers=servidor.sesion("ambar_sesiones")
    )
    assert r.status_code == 200, r.text
    _esta_cortada(servidor, conexion, mcp)


def test_pasar_a_administrador_de_plataforma_corta(servidor: Servidor) -> None:
    conexion = servidor.conectar("ambar_promovido")
    mcp = servidor.mcp(conexion.access)
    servidor.sql("UPDATE users SET role = 'platform_admin' WHERE username = 'ambar_promovido'")
    _esta_cortada(servidor, conexion, mcp)


def test_la_cuenta_demo_conecta_pero_no_administra_aplicaciones(
    servidor_nombres: Servidor,
) -> None:
    conexion = servidor_nombres.conectar("ambar_demo")
    sesion = servidor_nombres.sesion("ambar_demo")
    assert servidor_nombres.http.get("/oauth/applications", headers=sesion).status_code == 403
    identificador = servidor_nombres.sql(
        "SELECT id FROM oauth_grants WHERE user_id = ?",
        servidor_nombres.usuario_id("ambar_demo"),
    )[0][0]
    r = servidor_nombres.http.delete(f"/oauth/applications/{identificador}", headers=sesion)
    assert r.status_code in (403, 404), r.text
    assert servidor_nombres.estado_mcp(conexion.access) == 200


# --- 11. Registro de clientes ------------------------------------------------


@pytest.mark.parametrize(
    "redirect_uris",
    [
        ["javascript:alert(1)"],
        ["javascript://app.example.com/%0aalert(1)"],
        ["JavaScript:alert(1)"],
        ["data:text/html,<script>alert(1)</script>"],
        ["vbscript://x/y"],
        ["file:///etc/passwd"],
        ["file://host/archivo"],
        ["blob://app.example.com/x"],
        ["about:blank"],
        ["ftp://app.example.com/cb"],
        ["ws://app.example.com/cb"],
        ["wss://app.example.com/cb"],
        ["view-source://app.example.com/cb"],
        ["https://app.example.com/cb#fragmento"],
        ["https://persona:clave@app.example.com/cb"],
        ["https://persona@app.example.com/cb"],
        ["http://flota.example.com/cb"],
        ["http://127.0.0.1.malo.example/cb"],
        ["http://localhost.malo.example/cb"],
        ["//app.example.com/cb"],
        ["/solo/una/ruta"],
        ["https://app.example.com/" + "a" * 500],
        [f"https://app.example.com/{n}" for n in range(11)],
        [],
        [WEB, "javascript:alert(1)"],
    ],
)
def test_el_registro_rechaza_redirecciones_peligrosas(
    servidor_registro: Servidor, redirect_uris: list[str]
) -> None:
    r = servidor_registro.registrar(redirect_uris, client_name="Peligroso")
    assert 400 <= r.status_code < 500 and r.status_code != 429, f"{r.status_code} {r.text}"
    assert "client_id" not in r.json()


@pytest.mark.parametrize(
    "extra",
    [{}, {"token_endpoint_auth_method": "client_secret_basic"}],
    ids=["minimo", "pide_secreto"],
)
def test_el_registro_nunca_emite_secreto(
    servidor_registro: Servidor, extra: dict[str, str]
) -> None:
    r = servidor_registro.registrar(
        [WEB, "http://[::1]:8000/cb", "http://localhost/cb", PROPIO], **extra
    )
    if extra and r.status_code == 400:
        return  # Rechazar el pedido de secreto también cumple.
    assert r.status_code in (200, 201), r.text
    assert "client_secret" not in r.json()
    assert r.json()["token_endpoint_auth_method"] == "none"


@pytest.mark.parametrize(
    ("nombre", "esperado"),
    [
        (None, "Aplicación sin nombre"),
        ("Mi\u200b App\u202e\u2066", "Mi App"),
        ("N" * 200, "N" * 80),
    ],
    ids=["sin_nombre", "invisibles", "largo"],
)
def test_el_nombre_del_cliente_se_limpia(
    servidor_registro: Servidor, nombre: str | None, esperado: str
) -> None:
    extra = {} if nombre is None else {"client_name": nombre}
    client_id = servidor_registro.nuevo_cliente([WEB], **extra)
    r = servidor_registro.http.get(
        "/oauth/consent",
        params={"solicitud": servidor_registro.solicitud(client_id, WEB)},
        headers=servidor_registro.sesion("ambar_member"),
    )
    assert r.json()["client_name"] == esperado


def test_registrar_purga_los_clientes_viejos_sin_permiso(
    servidor_registro: Servidor,
) -> None:
    s = servidor_registro
    sin_uso = s.nuevo_cliente([WEB])
    en_uso = s.nuevo_cliente([WEB])
    conexion = s.conectar("ambar_member", en_uso, WEB)
    s.sql(
        "UPDATE oauth_clients SET created_at = ? WHERE client_id IN (?, ?)",
        PASADO, sin_uso, en_uso,
    )
    s.nuevo_cliente([WEB])
    quedan = {fila[0] for fila in s.sql("SELECT client_id FROM oauth_clients")}
    assert sin_uso not in quedan
    assert en_uso in quedan
    assert s.estado_mcp(conexion.access) == 200


def test_tope_de_sesenta_registros_por_hora(tmp_path: Path) -> None:
    with _levantar(tmp_path, _mcp_encendido) as s:
        for _ in range(60):
            s.nuevo_cliente([WEB])
        r = s.registrar([WEB])
        assert r.status_code == 429, r.text
