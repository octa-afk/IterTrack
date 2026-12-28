"""OAuth del MCP remoto: registro, permiso, tokens y cortes, con sesiones y tokens reales."""

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import func, select, update

from source.database.config import Settings, settings
from source.main import McpGate, app
from source.models.oauth import OAuthClient, OAuthCode, OAuthGrant, OAuthToken
from source.models.organization import Organization
from source.models.user import User
from source.services.auth import create_access_token
from source.services.rate_limit import RateLimiter, client_network
from tests.mcp_apoyo import (
    CLAVE,
    ORIGEN,
    RECURSO,
    RETORNO,
    autorizar,
    canjear,
    conectar,
    crear_usuario,
    decidir,
    enviar,
    llamar,
    nueva_app,
    parametros,
    pedir_codigo,
    pkce,
    refrescar,
    registrar,
    sesion,
    solicitar,
)


@pytest.fixture(autouse=True)
def empresas(sesiones):
    with sesiones() as db:
        una = Organization(name="Empresa Una", invitation_code="CODIGO-1")
        otra = Organization(name="Empresa Otra", invitation_code="CODIGO-2")
        db.add_all([una, otra])
        db.commit()
        crear_usuario(db, una, "lector")
        crear_usuario(db, una, "jefa", "org_admin")
        crear_usuario(db, una, "plataforma", "platform_admin")
        crear_usuario(db, otra, "lector2")


def cambiar(sesiones, tabla, *condiciones, **valores):
    with sesiones() as db:
        db.execute(update(tabla).where(*condiciones).values(**valores))
        db.commit()


def contar(sesiones, tabla, *condiciones):
    with sesiones() as db:
        return db.scalar(select(func.count()).select_from(tabla).where(*condiciones))


def sirve(http, token):
    estado = enviar(http, token).status_code
    assert estado in (200, 401)
    return estado == 200


# --- Metadatos y registro ---


def test_sin_token_dice_donde_autenticarse(mcp_api):
    respuesta = enviar(mcp_api, None)
    metadatos = f"{ORIGEN}/.well-known/oauth-protected-resource/mcp"
    assert respuesta.status_code == 401
    assert f'resource_metadata="{metadatos}"' in respuesta.headers["www-authenticate"]
    assert respuesta.headers["x-content-type-options"] == "nosniff"

    recurso = mcp_api.get(metadatos).json()
    assert recurso["resource"] == RECURSO
    assert recurso["authorization_servers"] == [ORIGEN]
    assert recurso["scopes_supported"] == ["flota:leer"]
    servidor = mcp_api.get("/.well-known/oauth-authorization-server").json()
    assert servidor["issuer"] == ORIGEN
    assert servidor["token_endpoint_auth_methods_supported"] == ["none"]
    assert servidor["code_challenge_methods_supported"] == ["S256"]
    for nombre in ("authorization", "token", "registration", "revocation"):
        assert servidor[f"{nombre}_endpoint"].startswith(f"{ORIGEN}/oauth/")


@pytest.mark.parametrize("metodo", [None, "none", "client_secret_post", "client_secret_basic"])
def test_el_registro_nunca_entrega_un_secreto(mcp_api, metodo):
    pedido = {"token_endpoint_auth_method": metodo} if metodo else {}
    respuesta = registrar(mcp_api, logo_uri="https://app.example.net/logo.png", **pedido)

    assert respuesta.status_code == 201
    datos = respuesta.json()
    assert datos["token_endpoint_auth_method"] == "none"
    assert not [clave for clave in datos if "secret" in clave]
    assert datos["scope"] == "flota:leer"
    assert "logo_uri" not in datos


@pytest.mark.parametrize(
    "uri",
    [
        "http://app.example.net/cb", "https://app.example.net/cb#x", "https://app.example.net/cb#",
        "https://ana@app.example.net/cb", "http://localhost@app.example.net/cb",
        "http://localhost.example.net/cb", "javascript://app/%0aalert(1)", "JavaScript://app/x",
        "data://app/x", "vbscript://app/x", "file://app/x", "blob://app/x", "about://app/x",
        "ftp://app/x", "ws://app/x", "wss://app/x", "view-source://app/x", "com.app:/sin-host",
        "https://app.example.net/" + "a" * 500,
    ],
)  # fmt: skip
def test_direcciones_de_retorno_peligrosas(mcp_api, sesiones, uri):
    # También si viene junto a una válida.
    respuesta = registrar(mcp_api, redirect_uris=[RETORNO, uri])
    assert respuesta.status_code == 400, respuesta.text
    assert contar(sesiones, OAuthClient) == 0


def test_cantidad_de_direcciones_de_retorno(mcp_api):
    assert registrar(mcp_api, redirect_uris=[]).status_code == 400
    muchas = [f"https://app.example.net/{i}" for i in range(11)]
    assert registrar(mcp_api, redirect_uris=muchas).status_code == 400
    assert registrar(mcp_api, redirect_uris=muchas[:10]).status_code == 201


@pytest.mark.parametrize(
    ("nombre", "queda"),
    [
        ("  Mi\u202e\u200b App\n ", "Mi App"),
        ("a" * 200, "a" * 80),
        ("\u200b\u3164 ", "Aplicación sin nombre"),
        (None, "Aplicación sin nombre"),
    ],
)
def test_nombre_de_la_aplicacion(mcp_api, nombre, queda):
    assert registrar(mcp_api, client_name=nombre).json()["client_name"] == queda


def test_registrar_purga_lo_que_ya_no_sirve(mcp_api, sesiones):
    viva = conectar(mcp_api)
    muerta = conectar(mcp_api)
    nunca_usada = nueva_app(mcp_api)
    reciente = nueva_app(mcp_api)
    hace_mucho = datetime.now(UTC) - timedelta(days=8)
    cambiar(sesiones, OAuthClient, OAuthClient.client_id != reciente, created_at=hace_mucho)
    with sesiones() as db:
        permiso = db.scalar(select(OAuthGrant.id).where(OAuthGrant.client_id == muerta.client_id))
    for tabla in (OAuthToken, OAuthCode):
        cambiar(sesiones, tabla, tabla.grant_id == permiso, expires_at=hace_mucho)

    nueva = nueva_app(mcp_api)

    with sesiones() as db:
        assert set(db.scalars(select(OAuthClient.client_id))) == {viva.client_id, reciente, nueva}
    assert nunca_usada not in (viva.client_id, reciente)
    assert contar(sesiones, OAuthGrant) == 1
    assert sirve(mcp_api, viva.acceso)


# --- Autorización ---


def test_solo_pkce_s256(mcp_api):
    app_id, (_, desafio) = nueva_app(mcp_api), pkce()
    casos = (
        {"code_challenge_method": "plain"},
        {"code_challenge": None},
        {"code_challenge": "corto"},
        {"code_challenge": desafio + "="},
    )
    for cambios in casos:
        destino = autorizar(mcp_api, app_id, desafio, **cambios).headers["location"]
        assert destino.startswith(RETORNO), cambios
        vuelta = parametros(destino)
        assert vuelta["error"] == "invalid_request"
        assert (vuelta["state"], vuelta["iss"]) == ("estado-1", ORIGEN)


@pytest.mark.parametrize(
    ("cambios", "error"),
    [
        ({"resource": "https://otra.example.com/mcp"}, "invalid_target"),
        ({"resource": f"{ORIGEN}/mcp/otra"}, "invalid_target"),
        ({"scope": "flota:escribir"}, "invalid_scope"),
        ({"response_type": "token"}, "unsupported_response_type"),
    ],
)
def test_pedidos_que_vuelven_con_error(mcp_api, cambios, error):
    respuesta = autorizar(mcp_api, nueva_app(mcp_api), pkce()[1], **cambios)
    vuelta = parametros(respuesta.headers["location"])
    assert (vuelta["error"], vuelta["iss"]) == (error, ORIGEN)


def test_alcance_y_recurso_ausentes_valen_los_unicos(mcp_api):
    app_id, (verificador, desafio) = nueva_app(mcp_api), pkce()
    solicitud = solicitar(mcp_api, app_id, desafio, scope=None, resource=None, redirect_uri=None)
    codigo = parametros(decidir(mcp_api, sesion(mcp_api), solicitud).json()["redirect_to"])["code"]
    respuesta = canjear(mcp_api, app_id, codigo, verificador, redirect_uri=None)
    assert respuesta.json()["scope"] == "flota:leer"
    assert sirve(mcp_api, respuesta.json()["access_token"])


@pytest.mark.parametrize(
    ("registrada", "pedida", "vale"),
    [
        ("http://127.0.0.1/cb", "http://127.0.0.1:53211/cb", True),
        ("http://localhost:3000/cb?a=1", "http://localhost:4000/cb?a=1", True),
        ("http://[::1]:3000/cb", "http://[::1]:4000/cb", True),
        ("http://127.0.0.1/cb", "HTTP://127.0.0.1:80/cb", True),
        ("cursor://editor/cb", "cursor://editor/cb", True),
        ("http://127.0.0.1/cb", "http://localhost:53211/cb", False),
        ("http://127.0.0.1/cb", "http://127.0.0.1:53211/otra", False),
        ("http://127.0.0.1/cb", "http://127.0.0.1:53211/cb/", False),
        ("http://127.0.0.1/cb", "http://127.0.0.1:53211/cb?a=1", False),
        ("http://127.0.0.1/cb", "http://127.0.0.1:53211/cb#x", False),
        ("http://127.0.0.1/cb", "https://127.0.0.1:53211/cb", False),
        ("http://127.0.0.1/cb", "http://ana@127.0.0.1:53211/cb", False),
        ("http://127.0.0.1/cb", "http://127.0.0.1:53211@evil.example/cb", False),
        ("http://127.0.0.1/cb", "http://127.0.0.1.evil.example/cb", False),
        ("https://app.example.net/cb", "https://app.example.net:8443/cb", False),
        ("https://app.example.net/cb", "https://app.example.net/CB", False),
        ("cursor://editor/cb", "cursor://editor:99/cb", False),
    ],
)
def test_comparacion_de_la_direccion_de_retorno(mcp_api, registrada, pedida, vale):
    app_id = nueva_app(mcp_api, redirect_uris=[registrada])
    respuesta = autorizar(mcp_api, app_id, pkce()[1], redirect_uri=pedida)
    # Si no coincide, no se redirige a ningún lado.
    assert respuesta.status_code == (302 if vale else 400)
    assert ("location" in respuesta.headers) is vale


def test_loopback_con_otro_puerto_de_punta_a_punta(mcp_api):
    app_id = nueva_app(mcp_api, redirect_uris=["http://127.0.0.1/cb"])
    verificador, desafio = pkce()
    uri = "http://127.0.0.1:53211/cb"
    solicitud = solicitar(mcp_api, app_id, desafio, redirect_uri=uri)
    destino = decidir(mcp_api, sesion(mcp_api), solicitud).json()["redirect_to"]
    assert destino.startswith(f"{uri}?")
    codigo = parametros(destino)["code"]
    assert canjear(mcp_api, app_id, codigo, verificador, redirect_uri=uri).status_code == 200


def test_cliente_desconocido(mcp_api):
    for client_id in ("no-existe", "nulo\x00"):
        respuesta = autorizar(mcp_api, client_id, pkce()[1])
        assert respuesta.status_code == 400
        assert "location" not in respuesta.headers


# --- Consentimiento ---


@pytest.mark.parametrize(
    ("uri", "host"),
    [
        (RETORNO, "app.example.net"),
        ("http://localhost:8123/cb", "esta computadora"),
        ("cursor://localhost/cb", "cursor://localhost"),
    ],
)
def test_la_pantalla_muestra_quien_pide_y_a_donde_vuelve(mcp_api, uri, host):
    solicitud = solicitar(
        mcp_api, nueva_app(mcp_api, redirect_uris=[uri]), pkce()[1], redirect_uri=uri
    )
    respuesta = mcp_api.get(
        "/oauth/consent", params={"solicitud": solicitud}, headers=sesion(mcp_api)
    )
    assert respuesta.json() == {
        "client_name": "Asistente",
        "redirect_host": host,
        "username": "lector",
        "full_name": "NOMBRE-CUENTA",
        "organization": "Empresa Una",
    }


def test_rechazar_no_crea_nada(mcp_api, sesiones):
    solicitud = solicitar(mcp_api, nueva_app(mcp_api), pkce()[1])
    destino = decidir(mcp_api, sesion(mcp_api), solicitud, aprobar=False).json()["redirect_to"]
    assert parametros(destino) == {"error": "access_denied", "state": "estado-1", "iss": ORIGEN}
    assert contar(sesiones, OAuthGrant) == 0


def test_aceptar_vuelve_con_codigo_state_e_iss(mcp_api):
    uri = "https://app.example.net/cb?a=1"
    app_id = nueva_app(mcp_api, redirect_uris=[uri])
    solicitud = solicitar(mcp_api, app_id, pkce()[1], redirect_uri=uri)
    respuesta = decidir(mcp_api, sesion(mcp_api), solicitud)
    vuelta = parametros(respuesta.json()["redirect_to"])
    assert set(vuelta) == {"a", "code", "state", "iss"}
    assert (vuelta["a"], vuelta["state"], vuelta["iss"]) == ("1", "estado-1", ORIGEN)
    assert respuesta.headers["cache-control"] == "no-store"


def test_solicitud_y_sesion_no_son_intercambiables(mcp_api):
    solicitud = solicitar(mcp_api, nueva_app(mcp_api), pkce()[1])
    cabeceras = sesion(mcp_api)
    como_sesion = {"Authorization": f"Bearer {solicitud}"}
    assert mcp_api.get("/auth/me", headers=como_sesion).status_code == 401
    assert decidir(mcp_api, como_sesion, solicitud).status_code == 401
    jwt_de_sesion = cabeceras["Authorization"].removeprefix("Bearer ")
    assert decidir(mcp_api, cabeceras, jwt_de_sesion).status_code == 400

    # Ni aunque la solicitud llevara un usuario.
    datos = jwt.decode(solicitud, options={"verify_signature": False})
    assert "sub" not in datos
    con_sub = jwt.encode({**datos, "sub": "lector", "ver": 0}, settings.secret_key, "HS256")
    assert mcp_api.get("/auth/me", headers={"Authorization": f"Bearer {con_sub}"}).status_code == 401


def test_solicitud_vencida_o_alterada(mcp_api):
    solicitud = solicitar(mcp_api, nueva_app(mcp_api), pkce()[1])
    datos = jwt.decode(solicitud, options={"verify_signature": False})
    vence_en = datos["exp"] - datetime.now(UTC).timestamp()
    assert 590 < vence_en <= 601
    vencida = jwt.encode(
        {**datos, "exp": datetime.now(UTC) - timedelta(seconds=1)}, settings.secret_key, "HS256"
    )
    ajena = jwt.encode(datos, "otra-clave-0123456789abcdef0123456789", "HS256")
    for mala in (vencida, ajena, solicitud[:-3], "", "x"):
        respuesta = decidir(mcp_api, sesion(mcp_api), mala)
        assert respuesta.status_code == 400
        assert isinstance(respuesta.json()["detail"], str)


def test_aprobar_dos_veces_no_sirve_sin_el_verificador(mcp_api):
    app_id, (verificador, desafio) = nueva_app(mcp_api), pkce()
    solicitud = solicitar(mcp_api, app_id, desafio)
    codigos = [
        parametros(decidir(mcp_api, sesion(mcp_api, u), solicitud).json()["redirect_to"])["code"]
        for u in ("lector", "lector2")
    ]
    assert codigos[0] != codigos[1]
    for codigo in codigos:
        assert canjear(mcp_api, app_id, codigo, pkce()[0]).json()["error"] == "invalid_grant"
        assert canjear(mcp_api, app_id, codigo, verificador).status_code == 200


def test_plataforma_no_puede_conectar(mcp_api, sesiones):
    solicitud = solicitar(mcp_api, nueva_app(mcp_api), pkce()[1])
    cabeceras = sesion(mcp_api, "plataforma")
    leer = mcp_api.get("/oauth/consent", params={"solicitud": solicitud}, headers=cabeceras)
    assert leer.status_code == decidir(mcp_api, cabeceras, solicitud).status_code == 403
    assert contar(sesiones, OAuthGrant) == 0


def test_los_errores_llevan_texto_en_espanol(mcp_api):
    cabeceras = sesion(mcp_api)
    respuestas = [
        mcp_api.get("/oauth/consent"),
        mcp_api.get("/oauth/applications"),
        mcp_api.get("/oauth/consent", headers=cabeceras),
        mcp_api.post("/oauth/consent", headers=cabeceras, json={"solicitud": "x"}),
        mcp_api.post(
            "/oauth/consent", headers=cabeceras, json={"solicitud": "x", "aprobar": "si"}
        ),
        mcp_api.post("/oauth/consent", headers=cabeceras, content=b"{"),
        mcp_api.delete("/oauth/applications/abc", headers=cabeceras),
        mcp_api.delete("/oauth/applications/99", headers=cabeceras),
    ]
    assert [r.status_code for r in respuestas] == [401, 401, 400, 422, 422, 422, 422, 404]
    for respuesta in respuestas:
        detalle = respuesta.json()["detail"]
        assert isinstance(detalle, str) and "authenticated" not in detalle


# --- Canje ---


def test_en_la_base_solo_hay_hashes(mcp_api, sesiones):
    pedido = pedir_codigo(mcp_api)
    tokens = canjear(mcp_api, pedido.client_id, pedido.codigo, pedido.verificador).json()
    with sesiones() as db:
        guardado = str(
            [list(r) for t in (OAuthCode, OAuthToken) for r in db.execute(select(*t.__table__.c))]
        )
    for secreto in (pedido.codigo, tokens["access_token"], tokens["refresh_token"]):
        assert secreto not in guardado


def test_canje_rechazado_si_algo_no_coincide(mcp_api):
    pedido = pedir_codigo(mcp_api)
    otra = nueva_app(mcp_api)
    bien = (pedido.client_id, pedido.codigo, pedido.verificador)
    assert canjear(mcp_api, otra, pedido.codigo, pedido.verificador).json()["error"] == "invalid_grant"
    assert canjear(mcp_api, *bien[:2], pkce()[0]).json()["error"] == "invalid_grant"
    for uri in ("https://app.example.net/otra", None):
        assert canjear(mcp_api, *bien, redirect_uri=uri).status_code == 400
    ajeno = canjear(mcp_api, *bien, resource="https://otra.example.com/mcp")
    assert ajeno.json()["error"] == "invalid_target"
    # Ninguno de esos intentos gastó el código.
    assert canjear(mcp_api, *bien, resource=RECURSO).status_code == 200


def test_codigo_vencido(mcp_api, sesiones):
    pedido = pedir_codigo(mcp_api)
    with sesiones() as db:
        vence = db.scalar(select(OAuthCode.expires_at)).replace(tzinfo=UTC)
    assert timedelta(seconds=50) < vence - datetime.now(UTC) <= timedelta(seconds=60)
    cambiar(sesiones, OAuthCode, expires_at=datetime.now(UTC) - timedelta(seconds=2))
    respuesta = canjear(mcp_api, pedido.client_id, pedido.codigo, pedido.verificador)
    assert respuesta.json()["error"] == "invalid_grant"
    assert contar(sesiones, OAuthToken) == 0


@pytest.mark.parametrize("vencido", [False, True])
def test_codigo_reutilizado_revoca_el_permiso(mcp_api, sesiones, vencido):
    pedido = pedir_codigo(mcp_api)
    bien = (pedido.client_id, pedido.codigo, pedido.verificador)
    tokens = canjear(mcp_api, *bien).json()
    assert sirve(mcp_api, tokens["access_token"])
    # Otra aplicación no puede cortar el permiso con un código que no es suyo.
    canjear(mcp_api, nueva_app(mcp_api), *bien[1:])
    assert sirve(mcp_api, tokens["access_token"])

    if vencido:
        cambiar(sesiones, OAuthCode, expires_at=datetime.now(UTC) - timedelta(minutes=5))
    assert canjear(mcp_api, *bien).json()["error"] == "invalid_grant"
    assert not sirve(mcp_api, tokens["access_token"])
    assert refrescar(mcp_api, pedido.client_id, tokens["refresh_token"]).status_code == 400


def test_canje_simultaneo_entrega_uno_solo(mcp_api, sesiones):
    pedido = pedir_codigo(mcp_api)
    with ThreadPoolExecutor(8) as hilos:
        respuestas = list(
            hilos.map(
                lambda _: canjear(mcp_api, pedido.client_id, pedido.codigo, pedido.verificador),
                range(8),
            )
        )
    assert sorted(r.status_code for r in respuestas) == [200] + [400] * 7
    assert contar(sesiones, OAuthToken) == 2


def test_refresco_rota_y_el_reuso_inmediato_no_revoca(mcp_api, sesiones):
    primera = conectar(mcp_api)
    respuesta = refrescar(mcp_api, primera.client_id, primera.refresco, resource=RECURSO)
    segunda = respuesta.json()
    assert respuesta.status_code == 200
    assert segunda["refresh_token"] != primera.refresco
    assert sirve(mcp_api, segunda["access_token"])

    assert refrescar(mcp_api, primera.client_id, primera.refresco).json()["error"] == "invalid_grant"
    assert sirve(mcp_api, segunda["access_token"])

    # Pasada la tolerancia, el mismo reuso corta todo.
    antes = datetime.now(UTC) - timedelta(seconds=61)
    cambiar(sesiones, OAuthToken, OAuthToken.used_at.is_not(None), used_at=antes)
    assert refrescar(mcp_api, primera.client_id, primera.refresco).json()["error"] == "invalid_grant"
    assert not sirve(mcp_api, segunda["access_token"])
    assert refrescar(mcp_api, primera.client_id, segunda["refresh_token"]).status_code == 400


def test_refresco_simultaneo_entrega_uno_y_conserva_el_permiso(mcp_api):
    conexion = conectar(mcp_api)
    with ThreadPoolExecutor(6) as hilos:
        respuestas = list(
            hilos.map(
                lambda _: refrescar(mcp_api, conexion.client_id, conexion.refresco), range(6)
            )
        )
    buenas = [r for r in respuestas if r.status_code == 200]
    assert len(buenas) == 1
    assert sirve(mcp_api, buenas[0].json()["access_token"])


def test_refresco_ajeno_vencido_o_de_otro_recurso(mcp_api, sesiones):
    conexion = conectar(mcp_api)
    otra = nueva_app(mcp_api)
    assert refrescar(mcp_api, otra, conexion.refresco).json()["error"] == "invalid_grant"
    assert refrescar(mcp_api, conexion.client_id, conexion.acceso).json()["error"] == "invalid_grant"
    ajeno = refrescar(mcp_api, conexion.client_id, conexion.refresco, resource="https://x.example/mcp")
    assert ajeno.json()["error"] == "invalid_target"
    cambiar(sesiones, OAuthToken, expires_at=datetime.now(UTC) - timedelta(seconds=2))
    assert refrescar(mcp_api, conexion.client_id, conexion.refresco).status_code == 400
    assert not sirve(mcp_api, conexion.acceso)


def test_la_aplicacion_puede_revocar_su_permiso(mcp_api):
    conexion, otra = conectar(mcp_api), conectar(mcp_api)
    datos = {"client_id": otra.client_id, "token": conexion.refresco}
    assert mcp_api.post("/oauth/revoke", data=datos).status_code == 200
    assert sirve(mcp_api, conexion.acceso)
    datos["client_id"] = conexion.client_id
    assert mcp_api.post("/oauth/revoke", data=datos).status_code == 200
    assert not sirve(mcp_api, conexion.acceso)
    assert sirve(mcp_api, otra.acceso)


# --- Separación entre credenciales ---


def test_cada_token_sirve_en_un_solo_lado(mcp_api):
    conexion = conectar(mcp_api)
    for token in (conexion.acceso, conexion.refresco):
        cabeceras = {"Authorization": f"Bearer {token}"}
        for ruta in ("/auth/me", "/trucks/live", "/oauth/applications"):
            assert mcp_api.get(ruta, headers=cabeceras).status_code == 401
    assert not sirve(mcp_api, conexion.refresco)
    assert not sirve(mcp_api, sesion(mcp_api)["Authorization"].removeprefix("Bearer "))


def test_token_de_otro_recurso_no_sirve(mcp_api, sesiones):
    conexion = conectar(mcp_api)
    cambiar(sesiones, OAuthToken, resource="https://otra.example.com/mcp")
    assert not sirve(mcp_api, conexion.acceso)


def test_el_token_interno_no_puede_escribir_en_ninguna_ruta(mcp_api, monkeypatch):
    """Recorre la API entera: una ruta nueva queda cubierta sin tocar este test."""
    # Con «Continuar con Google» apagado sus rutas darían `404` sin probar nada.
    monkeypatch.setattr(settings, "google_client_id", "cliente-de-prueba")
    interno = create_access_token({"sub": "jefa", "ver": 0, "solo_lectura": True})
    cabeceras = {"Authorization": f"Bearer {interno}"}
    assert mcp_api.get("/auth/me", headers=cabeceras).status_code == 200

    # `POST` públicos: no miran la sesión.
    publicas = {("POST", "/auth/login"), ("POST", "/auth/register")}
    # Autentican con su propio token o cookie, así que un JWT no entra.
    con_credencial_propia = {("POST", "/devices/ingest"), ("POST", "/auth/google/session")}
    revisadas = 0
    for ruta, operaciones in app.openapi()["paths"].items():
        for metodo in {m.upper() for m in operaciones} - {"GET"}:
            if (metodo, ruta) in publicas:
                continue
            url = ruta
            for nombre in ("{", "}"):
                url = url.replace(nombre, "")
            url = "/".join("1" if p.endswith("_id") or p == "id" else p for p in url.split("/"))
            respuesta = mcp_api.request(metodo, url, headers=cabeceras)
            esperado = 401 if (metodo, ruta) in con_credencial_propia else 403
            assert respuesta.status_code == esperado, (metodo, ruta, respuesta.text)
            if esperado == 403:
                assert "sólo lectura" in respuesta.json()["detail"], (metodo, ruta)
            revisadas += 1
    assert revisadas > 25


def test_ninguna_ruta_de_escritura_queda_fuera_de_openapi():
    """Si no, el recorrido anterior no la vería."""
    declaradas = set(app.openapi()["paths"])
    for contexto in _rutas(app.router.routes):
        metodos = set(getattr(contexto, "methods", None) or ()) - {"GET", "HEAD"}
        assert not metodos or contexto.path in declaradas, contexto.path


def _rutas(rutas):
    for ruta in rutas:
        incluido = getattr(ruta, "original_router", None)
        if incluido is None:
            yield ruta
        else:
            yield from _rutas(incluido.routes)


# --- Cortes ---


def _cerrar_sesiones(http, _sesiones):
    assert http.post("/auth/me/sessions/revoke", headers=sesion(http)).status_code == 200


def _cambiar_clave(http, _sesiones):
    datos = {"current_password": CLAVE, "new_password": "otraclavelarga456"}
    assert http.post("/auth/me/password", headers=sesion(http), json=datos).status_code == 200


def _deshabilitar(_http, sesiones):
    cambiar(sesiones, User, User.username == "lector", disabled=True)


def _ascender(_http, sesiones):
    cambiar(sesiones, User, User.username == "lector", role="platform_admin")


def _desconectar(http, _sesiones):
    cabeceras = sesion(http)
    [aplicacion] = http.get("/oauth/applications", headers=cabeceras).json()
    ruta = f"/oauth/applications/{aplicacion['id']}"
    assert http.delete(ruta, headers=cabeceras).status_code == 204
    assert http.delete(ruta, headers=cabeceras).status_code == 404
    assert http.get("/oauth/applications", headers=cabeceras).json() == []


@pytest.mark.parametrize(
    "cortar", [_cerrar_sesiones, _cambiar_clave, _deshabilitar, _ascender, _desconectar]
)
def test_cortes_inmediatos(mcp_api, sesiones, cortar):
    conexion, ajena = conectar(mcp_api), conectar(mcp_api, "lector2")
    pendiente = pedir_codigo(mcp_api)
    assert sirve(mcp_api, conexion.acceso)

    cortar(mcp_api, sesiones)

    assert not sirve(mcp_api, conexion.acceso)
    assert refrescar(mcp_api, conexion.client_id, conexion.refresco).status_code == 400
    if cortar is not _desconectar:
        canje = canjear(mcp_api, pendiente.client_id, pendiente.codigo, pendiente.verificador)
        assert canje.status_code == 400
    assert sirve(mcp_api, ajena.acceso)


def test_un_permiso_cortado_por_cerrar_sesiones_no_se_lista(mcp_api, sesiones):
    conectar(mcp_api)
    _cerrar_sesiones(mcp_api, sesiones)
    assert mcp_api.get("/oauth/applications", headers=sesion(mcp_api)).json() == []


# --- Aplicaciones conectadas ---


def test_aplicaciones_propias_mas_recientes_primero(mcp_api):
    conectar(mcp_api, client_id=nueva_app(mcp_api, client_name="Primera"))
    conexion = conectar(mcp_api, client_id=nueva_app(mcp_api, client_name="Segunda"))
    pedir_codigo(mcp_api)  # aceptada pero nunca conectada
    conectar(mcp_api, "lector2")
    assert sirve(mcp_api, conexion.acceso)

    segunda, primera = mcp_api.get("/oauth/applications", headers=sesion(mcp_api)).json()

    assert (segunda["client_name"], primera["client_name"]) == ("Segunda", "Primera")
    assert isinstance(segunda["id"], int)
    assert primera["last_used_at"] is None
    for fecha in (segunda["connected_at"], segunda["last_used_at"]):
        momento = datetime.fromisoformat(fecha)
        assert momento.utcoffset() == timedelta(0)
        assert abs(datetime.now(UTC) - momento) < timedelta(minutes=1)


def test_una_aplicacion_ajena_no_existe(mcp_api):
    conexion = conectar(mcp_api)
    [propia] = mcp_api.get("/oauth/applications", headers=sesion(mcp_api)).json()
    for usuario in ("lector2", "jefa"):
        ruta = f"/oauth/applications/{propia['id']}"
        assert mcp_api.delete(ruta, headers=sesion(mcp_api, usuario)).status_code == 404
    assert sirve(mcp_api, conexion.acceso)


def test_la_cuenta_demo_conecta_pero_no_ve_aplicaciones(mcp_api, monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", True)
    monkeypatch.setattr(settings, "demo_username", "lector")
    monkeypatch.setattr(settings, "demo_password", CLAVE)
    assert sirve(mcp_api, conectar(mcp_api).acceso)
    cabeceras = sesion(mcp_api)
    assert mcp_api.get("/oauth/applications", headers=cabeceras).status_code == 403
    assert mcp_api.delete("/oauth/applications/1", headers=cabeceras).status_code == 403


# --- Transporte, encendido y límites ---


def test_transporte(mcp_api):
    token = conectar(mcp_api).acceso
    assert enviar(mcp_api, token, Host="evil.example").status_code == 421
    assert enviar(mcp_api, token, Origin="https://evil.example").status_code == 403
    assert enviar(mcp_api, token, Origin=ORIGEN).status_code == 200
    assert mcp_api.get("/mcp", headers={"Authorization": f"Bearer {token}"}).status_code == 405
    grande = mcp_api.post("/oauth/register", content=b" " * 70_000)
    assert grande.status_code == 413


def test_apagado_no_hay_nada(client):
    assert client.get("/config").json()["mcp"] == {"enabled": False, "url": None}
    rutas = (*McpGate.PATHS, "/oauth/consent", "/oauth/applications", "/oauth/applications/1")
    for ruta in rutas:
        for metodo in ("GET", "POST", "DELETE"):
            assert client.request(metodo, ruta).status_code in (404, 405), (metodo, ruta)
    for ruta in McpGate.PATHS:
        assert client.post(ruta).status_code == 404


def test_encendido_se_anuncia_en_config_y_se_apaga_al_terminar(mcp_encendido):
    # Cada arranque necesita un servidor nuevo.
    for _ in range(2):
        with TestClient(mcp_encendido, base_url=ORIGEN) as http:
            assert http.get("/config").json()["mcp"] == {"enabled": True, "url": RECURSO}
            assert enviar(http, None).status_code == 401
    assert enviar(TestClient(mcp_encendido, base_url=ORIGEN), None).status_code == 404


def _settings(url):
    return Settings(
        _env_file=None, database_url="sqlite://", secret_key="x" * 32, mcp_public_url=url
    )


@pytest.mark.parametrize(
    "url",
    [
        "http://flota.example.com", "https://flota.example.com/", "https://flota.example.com/mcp",
        "https://flota.example.com?x=1", "https://ana:clave@flota.example.com", "flota.example.com",
        "https://Flota.example.com", "https://flota.example.com:443", "http://localhost.example.com",
        "https://flota.example.com:99999", "ftp://localhost", "https://", "si",
    ],
)  # fmt: skip
def test_una_direccion_publica_invalida_no_arranca(url):
    with pytest.raises(ValidationError, match=r"MCP_PUBLIC_URL|Port"):
        _settings(url)


@pytest.mark.parametrize(
    "url",
    ["", "https://flota.example.com", "https://flota.example.com:8443", "http://localhost:8000",
     "http://127.0.0.1:8000", "http://[::1]:8000"],
)  # fmt: skip
def test_direcciones_publicas_validas(url):
    assert _settings(f" {url} ").mcp_public_url == url


def test_limite_de_registros(mcp_api):
    estados = [registrar(mcp_api).status_code for _ in range(61)]
    assert estados == [201] * 60 + [429]
    assert int(registrar(mcp_api).headers["retry-after"]) > 60


def test_limites_por_ip_en_token_y_consentimiento(mcp_api):
    estados = [refrescar(mcp_api, "x", "y").status_code for _ in range(121)]
    assert estados == [401] * 120 + [429]
    cabeceras = sesion(mcp_api)
    estados = [decidir(mcp_api, cabeceras, "x").status_code for _ in range(61)]
    assert estados == [400] * 60 + [429]


def test_tope_de_llamadas_por_permiso(mcp_api):
    una, otra = conectar(mcp_api), conectar(mcp_api)
    resultados = [llamar(mcp_api, una.acceso, "alertas_equipos")["isError"] for _ in range(61)]
    assert resultados == [False] * 60 + [True]
    # Un token nuevo no renueva el cupo; otro permiso tiene el suyo.
    nuevo = refrescar(mcp_api, una.client_id, una.refresco).json()["access_token"]
    mensaje = llamar(mcp_api, nuevo, "alertas_equipos")["content"][0]["text"]
    assert "Demasiadas consultas" in mensaje
    assert not llamar(mcp_api, otra.acceso, "alertas_equipos")["isError"]


def test_el_limitador_no_acumula_golpes():
    ahora = [0.0]
    limitador = RateLimiter(clock=lambda: ahora[0])
    for _ in range(500):
        limitador.hit("clave", 10, 60)
        ahora[0] += 1
    assert len(limitador._hits["clave"]) <= 10


@pytest.mark.parametrize(
    ("ip", "red"),
    [
        ("192.0.2.7", "192.0.2.7"),
        ("2001:db8:1:2:aaaa::1", "2001:db8:1:2::/64"),
        ("testclient", "testclient"),
    ],
)
def test_ipv6_se_agrupa_por_red(ip, red):
    from starlette.requests import Request

    assert client_network(Request({"type": "http", "client": (ip, 1)})) == red


def test_los_registros_no_llevan_secretos(mcp_api, caplog):
    caplog.set_level(logging.DEBUG)
    # El umbral lo fija el arranque; `caplog` sólo cambia el del registro raíz.
    caplog.clear()
    pedido = pedir_codigo(mcp_api)
    tokens = canjear(mcp_api, pedido.client_id, pedido.codigo, pedido.verificador).json()
    llamar(mcp_api, tokens["access_token"], "flota_en_vivo", {"patente": "PATENTE-BUSCADA"})
    canjear(mcp_api, pedido.client_id, pedido.codigo, pedido.verificador)
    # El propio `TestClient` anota sus pedidos: sólo cuentan los del servidor.
    texto = "\n".join(
        r.getMessage() for r in caplog.records if r.name.split(".")[0] not in ("httpx2", "asyncio")
    )
    for secreto in (
        pedido.codigo, pedido.verificador, tokens["access_token"], tokens["refresh_token"],
        "PATENTE-BUSCADA", "solicitud=",
    ):  # fmt: skip
        assert secreto not in texto


@pytest.mark.parametrize(("metodo", "ruta"), [("GET", ""), ("DELETE", "/1")])
def test_la_cuenta_de_plataforma_no_administra_aplicaciones(mcp_api, metodo, ruta):
    respuesta = mcp_api.request(
        metodo, f"/oauth/applications{ruta}", headers=sesion(mcp_api, "plataforma")
    )

    assert respuesta.status_code == 403
