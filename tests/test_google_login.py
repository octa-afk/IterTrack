"""«Continuar con Google» contra un Google falso, sin salir nunca a la red.

El Google falso firma los `id_token` con un par de claves RSA generado acá y
contesta por `httpx.MockTransport`; las claves públicas se entregan reemplazando
la descarga de `PyJWKClient`.
"""

import base64
import hashlib
import importlib.util
import json
import logging
import os
import shutil
import socket
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from pydantic import ValidationError

from source.database.config import Settings, settings
from source.database.database import Base, get_db
from source.main import app
from source.models.user import User
from source.services import google_login
from source.services.auth import create_access_token, hash_password
from source.services.oauth import AuthorizationRequest, read_request, sign_request

ROOT = Path(__file__).resolve().parent.parent
ORIGEN = "https://flota.example.com"
CLIENT_ID = "cliente-de-prueba.apps.example.com"
CLIENT_SECRET = "secreto-de-prueba-que-no-debe-aparecer"
CLAVE = "clave-de-prueba-123"
CODIGOS = {"ok", "sin_cuenta", "deshabilitada", "ya_usada", "cancelado", "vencido", "error"}

LLAVE = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTRA_LLAVE = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _correr(modulo: Path, expresion: str, argumento: object) -> Any:
    """Evalúa `expresion` (usa `m` y `arg`) contra un módulo TypeScript, en Node."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node no está instalado")
    script = (
        f"const m = await import({json.dumps(modulo.as_uri())});"
        "const arg = JSON.parse(process.argv[1]);"
        f"console.log(JSON.stringify({expresion}));"
    )
    proceso = subprocess.run(
        [node, "--input-type=module", "-e", script, json.dumps(argumento)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if "ERR_UNKNOWN_FILE_EXTENSION" in proceso.stderr:
        pytest.skip("esta versión de Node no ejecuta TypeScript")
    assert proceso.returncode == 0, proceso.stderr
    return json.loads(proceso.stdout)


class GoogleFalso:
    """Lo mínimo de Google: recordar lo que se pidió y canjear un código una vez."""

    def __init__(self) -> None:
        self.pedidos: list[dict[str, str]] = []
        self.codigos: dict[str, dict] = {}
        self.emitidos: list[str] = []
        self.cambios: dict = {}
        self.llave = LLAVE
        self.algoritmo = "RS256"
        self.kid = "clave-1"
        self.responder = None

    def autorizar(self, url: str, sub: str = "sub-1", email: str = "g@example.com") -> dict:
        """La persona acepta en Google: devuelve lo que vuelve en la dirección."""
        parametros = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        codigo = f"codigo-secreto-{len(self.codigos) + 1}"
        self.codigos[codigo] = {"parametros": parametros, "sub": sub, "email": email}
        return {"code": codigo, "state": parametros["state"]}

    def token(self, request: httpx.Request) -> httpx.Response:
        assert str(request.url) == google_login.TOKEN_ENDPOINT
        assert request.method == "POST"
        datos = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.pedidos.append(datos)
        if self.responder:
            return self.responder(request)
        pedido = self.codigos.pop(datos["code"])
        parametros = pedido["parametros"]
        reto = base64.urlsafe_b64encode(hashlib.sha256(datos["code_verifier"].encode()).digest())
        assert reto.rstrip(b"=").decode() == parametros["code_challenge"]
        assert datos["client_id"] == CLIENT_ID
        assert datos["client_secret"] == CLIENT_SECRET
        assert datos["grant_type"] == "authorization_code"
        assert datos["redirect_uri"] == parametros["redirect_uri"]
        ahora = datetime.now(UTC)
        claims = {
            "iss": "https://accounts.google.com",
            "aud": CLIENT_ID,
            "sub": pedido["sub"],
            "email": pedido["email"],
            "nonce": parametros["nonce"],
            "iat": ahora,
            "exp": ahora + timedelta(hours=1),
        } | self.cambios
        claims = {k: v for k, v in claims.items() if v is not None}
        llave: Any = {"HS256": CLIENT_SECRET * 2, "none": None}.get(self.algoritmo, self.llave)
        id_token = jwt.encode(claims, llave, algorithm=self.algoritmo, headers={"kid": self.kid})
        self.emitidos.append(id_token)
        return httpx.Response(200, json={"id_token": id_token, "access_token": "ya29.no-guardar"})

    def claves(self) -> dict:
        jwk = jwt.algorithms.RSAAlgorithm.to_jwk(LLAVE.public_key(), as_dict=True)
        return {"keys": [jwk | {"kid": "clave-1", "use": "sig", "alg": "RS256"}]}


@pytest.fixture()
def google(monkeypatch):
    falso = GoogleFalso()
    monkeypatch.setattr(settings, "google_client_id", CLIENT_ID)
    monkeypatch.setattr(settings, "google_client_secret", CLIENT_SECRET)
    monkeypatch.setattr(settings, "google_public_url", ORIGEN)
    monkeypatch.setattr(
        google_login,
        "_http_client",
        lambda: httpx.Client(transport=httpx.MockTransport(falso.token)),
    )
    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", lambda _self: falso.claves())
    google_login._jwks_client.cache_clear()
    yield falso
    google_login._jwks_client.cache_clear()


def _navegador(origen: str = ORIGEN) -> TestClient:
    return TestClient(app, base_url=origen, follow_redirects=False)


@pytest.fixture()
def web(db_session):
    """Un navegador con la autenticación real: sólo se cambia la base."""
    app.dependency_overrides[get_db] = lambda: db_session
    with _navegador() as cliente:
        yield cliente
    app.dependency_overrides.clear()


def _usuario(db, org, nombre: str = "ana", **campos) -> User:
    user = User(
        username=nombre,
        email=campos.pop("email", f"{nombre}@example.com"),
        full_name=nombre.title(),
        hashed_password=hash_password(CLAVE),
        organization_id=org.id,
        **campos,
    )
    db.add(user)
    db.commit()
    return user


@pytest.fixture()
def ana(db_session, test_org):
    return _usuario(db_session, test_org)


def _bearer(user: User) -> dict[str, str]:
    token = create_access_token({"sub": user.username, "ver": user.token_version})
    return {"Authorization": f"Bearer {token}"}


def _empezar(web) -> str:
    respuesta = web.get("/auth/google/start")
    assert respuesta.status_code == 303, respuesta.text
    return respuesta.headers["location"]


def _pedir_vinculo(web, user, clave: str = CLAVE) -> httpx.Response:
    return web.post("/auth/google/link", json={"current_password": clave}, headers=_bearer(user))


def _volver(web, parametros: dict) -> httpx.Response:
    respuesta = web.get("/auth/google/callback", params=parametros)
    assert respuesta.status_code == 303, respuesta.text
    return respuesta


def _destino(respuesta: httpx.Response) -> tuple[str, str]:
    partes = urlsplit(respuesta.headers["location"])
    assert not partes.scheme and not partes.netloc
    parametros = parse_qs(partes.query)
    assert set(parametros) == {"google"}
    assert parametros["google"][0] in CODIGOS
    return partes.path, parametros["google"][0]


def _vincular(web, google, user, **identidad) -> tuple[str, str]:
    pedido = _pedir_vinculo(web, user)
    assert pedido.status_code == 200, pedido.text
    return _destino(_volver(web, google.autorizar(pedido.json()["url"], **identidad)))


def _entrar(web, google, **identidad) -> tuple[str, str]:
    return _destino(_volver(web, google.autorizar(_empezar(web), **identidad)))


def _cookies(respuesta: httpx.Response) -> SimpleCookie:
    jarra = SimpleCookie()
    for cabecera in respuesta.headers.get_list("set-cookie"):
        jarra.load(cabecera)
    return jarra


def _vinculada(db, user: User) -> str | None:
    db.refresh(user)
    return user.google_sub


# ---- Camino feliz ----


def test_vincular_y_entrar(web, google, db_session, ana):
    url = _pedir_vinculo(web, ana).json()["url"]
    partes = urlsplit(url)
    parametros = {k: v[0] for k, v in parse_qs(partes.query).items()}
    assert f"{partes.scheme}://{partes.netloc}{partes.path}" == google_login.AUTHORIZATION_ENDPOINT
    assert parametros["response_type"] == "code"
    assert parametros["scope"] == "openid email"
    assert parametros["code_challenge_method"] == "S256"
    assert parametros["redirect_uri"] == f"{ORIGEN}/auth/google/callback"
    assert parametros["client_id"] == CLIENT_ID
    assert "client_secret" not in parametros and "code_verifier" not in parametros
    assert "access_type" not in parametros

    assert _destino(_volver(web, google.autorizar(url))) == ("/ajustes", "ok")
    assert _vinculada(db_session, ana) == "sub-1"
    assert web.get("/auth/google", headers=_bearer(ana)).json() == {
        "linked": True,
        "email": "g@example.com",
    }

    web.cookies.clear()
    assert _entrar(web, google) == ("/", "ok")
    sesion = web.post("/auth/google/session")
    assert sesion.status_code == 200, sesion.text
    assert sesion.json()["token_type"] == "bearer"
    token = sesion.json()["access_token"]
    yo = web.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert yo.json()["username"] == "ana"
    # La cookie de resultado se borra al usarla.
    assert web.post("/auth/google/session").status_code == 401


def test_cada_intento_usa_valores_nuevos(web, google):
    uno, otro = (parse_qs(urlsplit(_empezar(web)).query) for _ in range(2))
    for nombre in ("state", "nonce", "code_challenge"):
        assert uno[nombre] != otro[nombre]


@pytest.mark.parametrize("emisor", ["https://accounts.google.com", "accounts.google.com"])
def test_admite_las_dos_formas_del_emisor(web, google, ana, emisor):
    google.cambios = {"iss": emisor}
    assert _vincular(web, google, ana) == ("/ajustes", "ok")


def test_otra_cuenta_de_google_reemplaza_a_la_anterior(web, google, db_session, ana):
    _vincular(web, google, ana, sub="sub-1")
    assert _vincular(web, google, ana, sub="sub-2") == ("/ajustes", "ok")
    assert _vinculada(db_session, ana) == "sub-2"


# ---- Apagado y configuración ----


@pytest.mark.parametrize(
    ("metodo", "ruta"),
    [
        ("GET", "/auth/google/start"),
        ("POST", "/auth/google/link"),
        ("GET", "/auth/google/callback"),
        ("POST", "/auth/google/session"),
        ("GET", "/auth/google"),
        ("DELETE", "/auth/google"),
    ],
)
def test_apagado_responde_404(web, ana, metodo, ruta):
    assert not settings.google_enabled
    for cabeceras in ({}, _bearer(ana)):
        respuesta = web.request(metodo, ruta, headers=cabeceras, json={"current_password": CLAVE})
        assert respuesta.status_code == 404
        assert respuesta.headers["cache-control"] == "no-store"
        assert "set-cookie" not in respuesta.headers


def test_config_dice_si_esta_encendido(web, monkeypatch):
    assert web.get("/config").json()["google"] == {"enabled": False}
    monkeypatch.setattr(settings, "google_client_id", CLIENT_ID)
    assert web.get("/config").json()["google"] == {"enabled": True}
    assert CLIENT_ID not in web.get("/config").text


def _configurar(**google) -> Settings:
    base = {"google_client_id": "", "google_client_secret": "", "google_public_url": ""}
    return Settings(
        _env_file=None,
        database_url="sqlite://",
        secret_key="s" * 40,
        **(base | google),
    )


COMPLETA = {
    "google_client_id": CLIENT_ID,
    "google_client_secret": CLIENT_SECRET,
    "google_public_url": ORIGEN,
}


def test_las_tres_variables_encienden_y_ninguna_apaga():
    assert _configurar(**COMPLETA).google_enabled
    assert not _configurar().google_enabled
    assert not _configurar(google_client_id="  ", google_client_secret=" ").google_enabled


@pytest.mark.parametrize(
    "presentes",
    [
        ("google_client_id",),
        ("google_client_secret",),
        ("google_public_url",),
        ("google_client_id", "google_client_secret"),
        ("google_client_id", "google_public_url"),
        ("google_client_secret", "google_public_url"),
    ],
)
def test_una_configuracion_parcial_no_vale_y_no_imprime_secretos(presentes):
    with pytest.raises(ValidationError, match="van juntas") as fallo:
        _configurar(**{nombre: COMPLETA[nombre] for nombre in presentes})
    assert CLIENT_SECRET not in str(fallo.value)
    assert "s" * 40 not in str(fallo.value)


@pytest.mark.parametrize(
    "origen",
    [
        "http://flota.example.com",
        "https://flota.example.com/",
        "https://flota.example.com/app",
        "https://Flota.example.com",
        "https://flota.example.com:443",
        "flota.example.com",
    ],
)
def test_el_origen_se_valida_como_el_del_mcp(origen):
    with pytest.raises(ValidationError, match="GOOGLE_PUBLIC_URL"):
        _configurar(**(COMPLETA | {"google_public_url": origen}))


def test_http_solo_en_localhost():
    local = _configurar(**(COMPLETA | {"google_public_url": "http://localhost:8000"}))
    assert local.google_enabled


def _entorno(tmp_path: Path, **extra: str) -> dict[str, str]:
    heredadas = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "SYSTEMROOT")
    entorno = {k: os.environ[k] for k in heredadas if k in os.environ}
    return entorno | {
        "DATABASE_URL": f"sqlite:///{tmp_path / 'google.db'}",
        "SECRET_KEY": "s" * 40,
        "MCP_PUBLIC_URL": "",
        "MCP_INCLUDE_NAMES": "false",
        "GOOGLE_CLIENT_ID": "",
        "GOOGLE_CLIENT_SECRET": "",
        "GOOGLE_PUBLIC_URL": "",
        "PYTHONDONTWRITEBYTECODE": "1",
    } | extra


def test_la_app_no_arranca_a_medio_configurar(tmp_path):
    proceso = subprocess.run(
        [sys.executable, "-c", "import source.main"],
        cwd=ROOT,
        env=_entorno(tmp_path, GOOGLE_CLIENT_SECRET=CLIENT_SECRET),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proceso.returncode != 0
    assert "van juntas" in proceso.stderr
    assert CLIENT_SECRET not in proceso.stderr
    assert "s" * 40 not in proceso.stderr


# ---- `state` ----


def test_sin_state_o_con_otro_no_se_llama_a_google(web, google, db_session, ana):
    vuelta = google.autorizar(_pedir_vinculo(web, ana).json()["url"])
    intento = web.cookies[google_login.INTENT_COOKIE]
    for parametros in (
        {"code": vuelta["code"]},
        {"code": vuelta["code"], "state": "otro"},
        {"code": vuelta["code"], "state": "ñandú"},
        {"error": "access_denied", "state": "otro"},
        {"error": "access_denied"},
    ):
        web.cookies.set(google_login.INTENT_COOKIE, intento, path=google_login.COOKIE_PATH)
        assert _destino(_volver(web, parametros)) == ("/ajustes", "vencido")
    assert google.pedidos == []
    assert _vinculada(db_session, ana) is None


def test_el_state_de_otro_navegador_no_sirve(web, google):
    vuelta = google.autorizar(_empezar(web))
    with _navegador() as ajeno:
        # Sin cookie de intento, y después con la suya propia.
        assert _destino(_volver(ajeno, vuelta)) == ("/", "vencido")
        _empezar(ajeno)
        assert _destino(_volver(ajeno, vuelta)) == ("/", "vencido")
        assert ajeno.post("/auth/google/session").status_code == 401
    assert google.pedidos == []


def test_un_intento_vencido(web, google, monkeypatch):
    monkeypatch.setattr(google_login, "INTENT_TTL", timedelta(seconds=-1))
    url = _empezar(web)
    vuelta = google.autorizar(url)
    # El navegador ya la habría tirado: se la manda a mano.
    cabecera = web.get("/auth/google/start").headers["set-cookie"]
    valor = cabecera.split(";")[0].split("=", 1)[1]
    web.cookies.set(google_login.INTENT_COOKIE, valor, path=google_login.COOKIE_PATH)
    assert _destino(_volver(web, vuelta)) == ("/", "vencido")
    assert google.pedidos == []


def test_el_callback_no_se_puede_repetir(web, google):
    vuelta = google.autorizar(_empezar(web))
    _volver(web, vuelta)
    assert _destino(_volver(web, vuelta)) == ("/", "vencido")
    assert len(google.pedidos) == 1


# ---- `id_token` ----


@pytest.mark.parametrize(
    "falla",
    [
        {"cambios": {"nonce": "otro"}},
        {"cambios": {"nonce": None}},
        {"cambios": {"aud": "otro-cliente"}},
        {"cambios": {"aud": [CLIENT_ID, "otro-cliente"]}},
        {"cambios": {"aud": None}},
        {"cambios": {"iss": "https://accounts.example.com"}},
        {"cambios": {"iss": None}},
        {"cambios": {"exp": datetime.now(UTC) - timedelta(minutes=5)}},
        {"cambios": {"exp": None}},
        {"cambios": {"sub": ""}},
        {"cambios": {"sub": None}},
        {"cambios": {"sub": "x" * 256}},
        {"cambios": {"sub": 123}},
        {"llave": OTRA_LLAVE},
        {"algoritmo": "none"},
        {"algoritmo": "HS256"},
        {"algoritmo": "RS384"},
        {"kid": "desconocida"},
    ],
    ids=str,
)
def test_un_id_token_malo_no_entra(web, google, db_session, ana, falla):
    ana.google_sub = "sub-1"
    db_session.commit()
    for nombre, valor in falla.items():
        setattr(google, nombre, valor)

    respuesta = _volver(web, google.autorizar(_empezar(web)))

    assert _destino(respuesta) == ("/", "error")
    assert google_login.RESULT_COOKIE not in _cookies(respuesta)
    assert web.post("/auth/google/session").status_code == 401


def test_sin_email_vincula_igual(web, google, db_session, ana):
    google.cambios = {"email": None}
    assert _vincular(web, google, ana) == ("/ajustes", "ok")
    assert web.get("/auth/google", headers=_bearer(ana)).json() == {"linked": True, "email": None}


# ---- Vuelta de Google ----


def test_cancelar_y_otros_errores(web, google):
    for parametros, codigo in (
        ({"error": "access_denied"}, "cancelado"),
        ({"error": "<script>"}, "error"),
        ({}, "error"),
    ):
        state = parse_qs(urlsplit(_empezar(web)).query)["state"][0]
        respuesta = _volver(web, parametros | {"state": state})
        assert _destino(respuesta) == ("/", codigo)
        assert "script" not in respuesta.headers["location"]
    assert google.pedidos == []


def _sin_red(request):
    raise httpx.ConnectError("sin red", request=request)


def _lento(request):
    raise httpx.ReadTimeout("tarde", request=request)


@pytest.mark.parametrize(
    "responder",
    [
        _sin_red,
        _lento,
        lambda _r: httpx.Response(500, text="boom"),
        lambda _r: httpx.Response(400, json={"error": "invalid_grant"}),
        lambda _r: httpx.Response(302, headers={"location": "https://otro.example.com/"}),
        lambda _r: httpx.Response(200, text="<html>"),
        lambda _r: httpx.Response(200, json={}),
        lambda _r: httpx.Response(200, json=[]),
        lambda _r: httpx.Response(200, json={"id_token": "basura"}),
        lambda _r: httpx.Response(200, json={"id_token": 7}),
    ],
)
def test_google_caido_o_raro(web, google, responder):
    google.responder = responder
    assert _entrar(web, google) == ("/", "error")


@pytest.mark.parametrize(
    "claves",
    [
        jwt.PyJWKClientConnectionError("sin red"),
        {"keys": []},
        {"otra": "cosa"},
        [],
    ],
    ids=str,
)
def test_las_claves_de_google_no_llegan(web, google, monkeypatch, claves):
    def bajar(_self):
        if isinstance(claves, Exception):
            raise claves
        return claves

    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", bajar)
    assert _entrar(web, google) == ("/", "error")


# ---- Cuentas ----


def test_un_sub_de_otra_cuenta_no_se_mueve(web, google, db_session, test_org, ana):
    beto = _usuario(db_session, test_org, "beto")
    _vincular(web, google, ana)

    assert _vincular(web, google, beto) == ("/ajustes", "ya_usada")
    assert _vinculada(db_session, ana) == "sub-1"
    assert _vinculada(db_session, beto) is None


def test_la_carrera_por_un_sub_la_resuelve_el_indice(
    web, google, db_session, test_org, ana, monkeypatch
):
    beto = _usuario(db_session, test_org, "beto")
    _vincular(web, google, ana)
    vuelta = google.autorizar(_pedir_vinculo(web, beto).json()["url"])
    # La consulta previa no lo ve, como si la otra cuenta lo tomara justo después.
    monkeypatch.setattr(db_session, "scalar", lambda *_a, **_k: None)

    assert _destino(_volver(web, vuelta)) == ("/ajustes", "ya_usada")
    monkeypatch.undo()
    assert _vinculada(db_session, beto) is None
    assert _vinculada(db_session, ana) == "sub-1"


def test_un_email_igual_al_de_un_usuario_no_alcanza(web, google, db_session, ana):
    assert _entrar(web, google, email=ana.email) == ("/", "sin_cuenta")
    assert web.post("/auth/google/session").status_code == 401
    assert _vinculada(db_session, ana) is None
    assert db_session.query(User).count() == 1


def test_una_cuenta_deshabilitada(web, google, db_session, ana):
    _vincular(web, google, ana)
    vuelta = google.autorizar(_pedir_vinculo(web, ana).json()["url"])
    ana.disabled = True
    db_session.commit()

    assert _destino(_volver(web, vuelta)) == ("/ajustes", "deshabilitada")
    assert _entrar(web, google) == ("/", "deshabilitada")
    assert web.post("/auth/google/session").status_code == 401


def test_deshabilitada_entre_la_vuelta_y_la_sesion(web, google, db_session, ana):
    _vincular(web, google, ana)
    assert _entrar(web, google) == ("/", "ok")
    ana.disabled = True
    db_session.commit()
    assert web.post("/auth/google/session").status_code == 401


def test_token_version_cambiada_mientras_se_vincula(web, google, db_session, ana):
    vuelta = google.autorizar(_pedir_vinculo(web, ana).json()["url"])
    ana.token_version += 1
    db_session.commit()

    assert _destino(_volver(web, vuelta)) == ("/ajustes", "vencido")
    assert _vinculada(db_session, ana) is None


def test_token_version_cambiada_antes_de_la_sesion(web, google, db_session, ana):
    _vincular(web, google, ana)
    assert _entrar(web, google) == ("/", "ok")
    ana.token_version += 1
    db_session.commit()
    assert web.post("/auth/google/session").status_code == 401


def test_cambiar_la_contrasena_no_desvincula(web, google, db_session, ana):
    _vincular(web, google, ana)
    cambio = web.post(
        "/auth/me/password",
        json={"current_password": CLAVE, "new_password": "otra-clave-larga-456"},
        headers=_bearer(ana),
    )
    assert cambio.status_code == 200
    assert _vinculada(db_session, ana) == "sub-1"
    assert _entrar(web, google) == ("/", "ok")


@pytest.mark.parametrize("role", ["member", "org_admin", "platform_admin"])
def test_cualquier_rol_puede_vincular(web, google, db_session, test_org, role):
    user = _usuario(db_session, test_org, "rol", role=role)
    assert _vincular(web, google, user) == ("/ajustes", "ok")


def test_la_cuenta_demo_no_vincula(web, google, db_session, ana, monkeypatch):
    vuelta = google.autorizar(_pedir_vinculo(web, ana).json()["url"])
    monkeypatch.setattr(settings, "demo_mode", True)
    monkeypatch.setattr(settings, "demo_username", ana.username)
    monkeypatch.setattr(settings, "demo_password", CLAVE)

    assert _destino(_volver(web, vuelta)) == ("/ajustes", "error")
    assert _vinculada(db_session, ana) is None
    respuesta = _pedir_vinculo(web, ana)
    assert respuesta.status_code == 403
    assert "set-cookie" not in respuesta.headers


# ---- Contraseña ----


def test_la_contrasena_errada_no_crea_el_intento_y_tiene_tope(web, google, ana):
    for _ in range(settings.login_max_failures_per_user):
        respuesta = _pedir_vinculo(web, ana, "equivocada")
        assert respuesta.status_code == 400
        assert "set-cookie" not in respuesta.headers
    bloqueado = _pedir_vinculo(web, ana)
    assert bloqueado.status_code == 429
    assert int(bloqueado.headers["retry-after"]) > 0
    assert bloqueado.headers["cache-control"] == "no-store"
    # El contador es el mismo que el del cambio de contraseña.
    cambio = web.post(
        "/auth/me/password",
        json={"current_password": CLAVE, "new_password": "otra-clave-larga-456"},
        headers=_bearer(ana),
    )
    assert cambio.status_code == 429


def test_vincular_exige_sesion_y_no_repite_lo_recibido(web, google, ana):
    assert web.post("/auth/google/link", json={"current_password": CLAVE}).status_code == 401
    respuesta = web.post(
        "/auth/google/link",
        json={"current_password": "secreta" * 40},
        headers=_bearer(ana),
    )
    assert respuesta.status_code == 422
    assert "secreta" not in respuesta.text
    assert respuesta.headers["cache-control"] == "no-store"


# ---- Cookies ----


def _atributos(respuesta, nombre: str) -> dict:
    morsel = _cookies(respuesta)[nombre]
    return {
        "httponly": bool(morsel["httponly"]),
        "secure": bool(morsel["secure"]),
        "samesite": morsel["samesite"].lower(),
        "path": morsel["path"],
        "max-age": morsel["max-age"],
        "domain": morsel["domain"],
    }


def _esperados(samesite: str, edad: str, secure: bool = True) -> dict:
    return {
        "httponly": True,
        "secure": secure,
        "samesite": samesite,
        "path": "/auth/google",
        "max-age": edad,
        "domain": "",
    }


def test_atributos_de_las_cookies(web, google, ana):
    inicio = web.get("/auth/google/start")
    assert _atributos(inicio, google_login.INTENT_COOKIE) == _esperados("lax", "600")
    vinculo = _pedir_vinculo(web, ana)
    assert _atributos(vinculo, google_login.INTENT_COOKIE) == _esperados("lax", "600")
    _volver(web, google.autorizar(vinculo.json()["url"]))

    vuelta = _volver(web, google.autorizar(_empezar(web)))
    assert _atributos(vuelta, google_login.INTENT_COOKIE) == _esperados("lax", "0")
    assert _atributos(vuelta, google_login.RESULT_COOKIE) == _esperados("strict", "60")
    sesion = web.post("/auth/google/session")
    assert _atributos(sesion, google_login.RESULT_COOKIE) == _esperados("strict", "0")


def test_sin_https_las_cookies_no_son_secure(web, google, monkeypatch):
    monkeypatch.setattr(settings, "google_public_url", "http://localhost:8000")
    inicio = web.get("/auth/google/start")
    assert _atributos(inicio, google_login.INTENT_COOKIE) == _esperados("lax", "600", False)


@pytest.mark.parametrize("parametros", [{}, {"state": "x"}, {"error": "access_denied"}])
def test_el_callback_siempre_borra_la_cookie_de_intento(web, google, parametros):
    _empezar(web)
    respuesta = _volver(web, parametros)
    assert _cookies(respuesta)[google_login.INTENT_COOKIE]["max-age"] == "0"
    assert google_login.INTENT_COOKIE not in web.cookies


def _leer_cookies(web, google, ana) -> tuple[str, str]:
    _vincular(web, google, ana)
    _empezar(web)
    intento = web.cookies[google_login.INTENT_COOKIE]
    _volver(web, google.autorizar(_empezar(web)))
    resultado = web.cookies[google_login.RESULT_COOKIE]
    web.cookies.clear()
    return intento, resultado


def _solicitud_oauth() -> str:
    return sign_request(AuthorizationRequest("c", f"{ORIGEN}/cb", True, "reto", None))


def test_ninguna_cookie_sirve_como_sesion(web, google, ana):
    for token in _leer_cookies(web, google, ana):
        assert "sub" not in jwt.decode(token, options={"verify_signature": False})
        respuesta = web.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert respuesta.status_code == 401
        with pytest.raises(Exception, match="no es válido"):
            read_request(token)


def test_ni_una_sirve_como_la_otra_ni_sirve_otro_token(web, google, ana):
    intento, resultado = _leer_cookies(web, google, ana)
    sesion = create_access_token({"sub": ana.username, "ver": 0, "uid": ana.id})
    state = jwt.decode(intento, options={"verify_signature": False})["state"]

    for ajeno in (intento, sesion, _solicitud_oauth()):
        web.cookies.clear()
        web.cookies.set(google_login.RESULT_COOKIE, ajeno, path=google_login.COOKIE_PATH)
        assert web.post("/auth/google/session").status_code == 401
    for ajeno in (resultado, sesion, _solicitud_oauth()):
        web.cookies.clear()
        web.cookies.set(google_login.INTENT_COOKIE, ajeno, path=google_login.COOKIE_PATH)
        respuesta = _volver(web, {"code": "x", "state": state})
        assert _destino(respuesta) == ("/", "vencido")


def test_una_cookie_firmada_con_otra_clave_no_vale(web, google, ana):
    falsa = jwt.encode(
        {
            "uid": ana.id,
            "ver": 0,
            "aud": google_login.RESULT_AUDIENCE,
            "exp": datetime.now(UTC) + timedelta(minutes=1),
        },
        "x" * 40,
        algorithm="HS256",
    )
    web.cookies.set(google_login.RESULT_COOKIE, falsa, path=google_login.COOKIE_PATH)
    assert web.post("/auth/google/session").status_code == 401


# ---- Desvincular y lo que no sale ----


def test_desvincular(web, google, db_session, ana):
    assert web.delete("/auth/google").status_code == 401
    assert web.delete("/auth/google", headers=_bearer(ana)).status_code == 404
    _vincular(web, google, ana)

    assert web.delete("/auth/google", headers=_bearer(ana)).status_code == 204
    db_session.refresh(ana)
    assert (ana.google_sub, ana.google_email) == (None, None)
    assert web.delete("/auth/google", headers=_bearer(ana)).status_code == 404
    assert _entrar(web, google) == ("/", "sin_cuenta")


def test_el_perfil_y_los_integrantes_no_muestran_google(web, google, db_session, test_org):
    admin = _usuario(db_session, test_org, "jefa", role="org_admin")
    _vincular(web, google, admin, sub="sub-secreto", email="privado@google.example")

    respuestas = [
        web.get("/auth/me", headers=_bearer(admin)),
        web.patch("/auth/me", json={"full_name": "Otra"}, headers=_bearer(admin)),
        web.get(f"/organizations/{test_org.id}/members", headers=_bearer(admin)),
    ]
    for respuesta in respuestas:
        assert respuesta.status_code == 200
        for oculto in ("google", "sub-secreto"):
            assert oculto not in respuesta.text


def test_ni_logs_ni_direcciones_llevan_secretos(web, google, ana, caplog):
    caplog.set_level(logging.DEBUG)
    direcciones = []
    vinculo = _pedir_vinculo(web, ana).json()["url"]
    direcciones.append(vinculo)
    direcciones.append(_volver(web, google.autorizar(vinculo)).headers["location"])
    direcciones.append(_empezar(web))
    direcciones.append(_volver(web, google.autorizar(direcciones[-1])).headers["location"])
    cookie = web.cookies[google_login.RESULT_COOKIE]
    token = web.post("/auth/google/session").json()["access_token"]
    google.cambios = {"nonce": "otro"}
    direcciones.append(_volver(web, google.autorizar(_empezar(web))).headers["location"])

    secretos = [CLIENT_SECRET, token, cookie, "ya29.no-guardar", *google.emitidos]
    secretos += [pedido["code_verifier"] for pedido in google.pedidos]
    codigos = [pedido["code"] for pedido in google.pedidos]
    # El cliente de pruebas anota sus propias direcciones: sólo cuentan las del servidor.
    registros = "\n".join(
        r.getMessage() for r in caplog.records if r.name.startswith(("source", "uvicorn"))
    )
    assert "Ingreso con Google rechazado: InvalidTokenError" in registros
    for secreto in secretos + codigos:
        assert secreto not in registros
    for secreto in secretos:
        assert secreto not in "\n".join(direcciones)
        assert secreto not in caplog.text


def test_el_log_de_accesos_oculta_la_consulta_del_callback(caplog):
    caplog.set_level(logging.INFO, logger="uvicorn.access")
    registro = logging.getLogger("uvicorn.access")
    formato = '%s - "%s %s HTTP/%s" %d'
    registro.info(formato, "c", "GET", "/auth/google/callback?state=s&code=oculto", "1.1", 303)
    registro.info(formato, "c", "GET", "/trucks?plate=visible", "1.1", 200)

    assert "oculto&" not in caplog.text and "code=" not in caplog.text
    assert "/auth/google/callback?[oculto]" in caplog.text
    assert "/trucks?plate=visible" in caplog.text


def test_un_uvicorn_real_no_anota_el_codigo(tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        puerto = s.getsockname()[1]
    base = f"http://127.0.0.1:{puerto}"
    salida = tmp_path / "uvicorn.log"
    with salida.open("w") as destino:
        proceso = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "source.main:app", "--port", str(puerto)],
            cwd=ROOT,
            env=_entorno(
                tmp_path,
                GOOGLE_CLIENT_ID=CLIENT_ID,
                GOOGLE_CLIENT_SECRET=CLIENT_SECRET,
                GOOGLE_PUBLIC_URL=base,
            ),
            stdout=destino,
            stderr=subprocess.STDOUT,
        )
        try:
            for _ in range(200):
                try:
                    httpx.get(f"{base}/health")
                    break
                except httpx.TransportError:
                    time.sleep(0.1)
            respuesta = httpx.get(f"{base}/auth/google/callback?state=abc&code=codigo-unico-9")
        finally:
            proceso.terminate()
            proceso.wait(timeout=20)
    texto = salida.read_text()
    assert respuesta.headers["location"] == "/?google=vencido"
    assert "/auth/google/callback?[oculto]" in texto, texto
    assert "codigo-unico-9" not in texto


# ---- Límites y caché ----


@pytest.mark.parametrize("ruta", ["/auth/google/start", "/auth/google/callback"])
def test_tope_en_las_navegaciones(web, google, ruta):
    for _ in range(google_login.MAX_PER_MINUTE):
        web.get(ruta)
    respuesta = web.get(ruta)
    assert respuesta.status_code == 303
    assert respuesta.headers["location"] == "/?google=error"
    assert google_login.INTENT_COOKIE not in web.cookies
    assert google.pedidos == []


def test_con_el_tope_agotado_el_callback_no_llama_a_google(web, google):
    for _ in range(google_login.MAX_PER_MINUTE):
        web.get("/auth/google/callback")
    web.cookies.clear()
    assert _entrar(web, google) == ("/", "error")
    assert google.pedidos == []


def test_tope_de_la_sesion(web, google):
    for _ in range(google_login.MAX_PER_MINUTE):
        assert web.post("/auth/google/session").status_code == 401
    respuesta = web.post("/auth/google/session")
    assert respuesta.status_code == 429
    assert int(respuesta.headers["retry-after"]) > 0
    assert respuesta.headers["cache-control"] == "no-store"


def test_nada_se_guarda_en_cache(web, google, ana):
    vinculo = _pedir_vinculo(web, ana)
    respuestas = [
        vinculo,
        web.get("/auth/google/start"),
        _volver(web, {}),
        web.post("/auth/google/session"),
        web.get("/auth/google", headers=_bearer(ana)),
        web.get("/auth/google"),
        web.delete("/auth/google", headers=_bearer(ana)),
    ]
    _vincular(web, google, ana)
    respuestas.append(web.delete("/auth/google", headers=_bearer(ana)))
    for respuesta in respuestas:
        assert respuesta.headers["cache-control"] == "no-store", respuesta.url


def test_la_respuesta_de_google_no_se_guarda(web, google, db_session, ana):
    _vincular(web, google, ana)
    db_session.refresh(ana)
    fila = json.dumps({c.name: str(getattr(ana, c.name)) for c in User.__table__.columns})
    assert "ya29" not in fila
    assert google.emitidos[0] not in fila


# ---- Migración ----

MIGRACION = ROOT / "alembic" / "versions" / "c6e1a8f4b2d9_add_google_link_to_users.py"


def _aplicar(conn, paso: str) -> None:
    spec = importlib.util.spec_from_file_location("migracion_google", MIGRACION)
    assert spec and spec.loader
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    with Operations.context(MigrationContext.configure(conn)):
        getattr(modulo, paso)()


def _columnas(conn) -> set[str]:
    return {c["name"] for c in sa.inspect(conn).get_columns("users")}


def test_la_migracion_sube_y_baja_sin_perder_usuarios():
    with sa.create_engine("sqlite://").begin() as conn:
        conn.execute(sa.text("CREATE TABLE users (id INTEGER PRIMARY KEY, username VARCHAR)"))
        conn.execute(sa.text("INSERT INTO users VALUES (1, 'ana'), (2, 'beto')"))

        _aplicar(conn, "upgrade")
        assert {"google_sub", "google_email"} <= _columnas(conn)
        # Varias cuentas sin vincular conviven; un mismo `sub` no se repite.
        conn.execute(sa.text("UPDATE users SET google_sub = 's' WHERE id = 1"))
        with pytest.raises(sa.exc.IntegrityError):
            conn.execute(sa.text("UPDATE users SET google_sub = 's' WHERE id = 2"))

        _aplicar(conn, "downgrade")
        assert _columnas(conn) == {"id", "username"}
        assert conn.execute(sa.text("SELECT count(*) FROM users")).scalar() == 2


def test_la_migracion_deja_lo_mismo_que_el_modelo():
    with sa.create_engine("sqlite://").begin() as conn:
        Base.metadata.create_all(conn)
        _aplicar(conn, "downgrade")
        _aplicar(conn, "upgrade")
        contexto = MigrationContext.configure(
            conn,
            opts={
                "include_object": lambda _o, nombre, tipo, *_: tipo != "table" or nombre == "users"
            },
        )
        assert compare_metadata(contexto, Base.metadata) == []


def test_la_migracion_cuelga_de_la_cabeza_anterior():
    cfg = Config()
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    script = ScriptDirectory.from_config(cfg)

    assert len(script.get_heads()) == 1
    assert script.get_revision("c6e1a8f4b2d9").down_revision == "a9e4c7b2d5f8"


# ---- Los dos módulos sin imports de la SPA ----

LIB = ROOT / "frontend" / "src" / "lib"


def test_volver_guardado_se_valida_otra_vez():
    resultado = _correr(
        LIB / "redireccion.ts",
        "(() => { const datos = new Map(); globalThis.sessionStorage = {"
        " getItem: (k) => datos.get(k) ?? null, setItem: (k, v) => datos.set(k, v),"
        " removeItem: (k) => datos.delete(k) };"
        " return arg.map((v) => { m.guardarVuelta(v); return m.leerVuelta(); }); })()",
        ["/autorizar?solicitud=abc", "https://evil.example.com/", "//evil.example.com", None],
    )
    assert resultado == ["/autorizar?solicitud=abc", None, None, None]


def test_la_direccion_no_puede_escribir_en_la_pantalla():
    codigos = ["ok", "constructor", "__proto__", "toString", "<b>hola</b>", "", None]
    resultado = _correr(
        LIB / "google.ts", "arg.map((c) => m.errorAlEntrar(c) + m.errorAlVincular(c))", codigos
    )
    assert resultado == [""] * len(codigos)


def test_cada_codigo_de_error_tiene_su_texto():
    errores = sorted(CODIGOS - {"ok"})
    entrar = _correr(LIB / "google.ts", "arg.map(m.errorAlEntrar)", errores)
    vincular = _correr(LIB / "google.ts", "arg.map(m.errorAlVincular)", errores)
    for codigo, uno, otro in zip(errores, entrar, vincular, strict=True):
        assert (uno != "") == (codigo != "ya_usada"), codigo
        assert (otro != "") == (codigo != "sin_cuenta"), codigo
