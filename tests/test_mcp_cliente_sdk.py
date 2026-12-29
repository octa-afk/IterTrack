"""El cliente del SDK oficial contra la app en memoria, sin atajos entre pasos."""

import asyncio
from contextlib import asynccontextmanager

import httpx2
import pytest
from mcp import Client
from mcp.client.auth import OAuthClientProvider
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import AuthorizationCodeResult, OAuthClientMetadata

from source.models.organization import Organization
from source.models.truck import Truck
from tests.mcp_apoyo import CLAVE, ORIGEN, RECURSO, crear_usuario, parametros

LOCAL = "http://127.0.0.1:53211/callback"


class Memoria:
    tokens = None
    cliente = None

    async def get_tokens(self):
        return self.tokens

    async def set_tokens(self, tokens):
        self.tokens = tokens

    async def get_client_info(self):
        return self.cliente

    async def set_client_info(self, client_info):
        self.cliente = client_info


class Persona:
    """Navegador y aplicación de una persona: abre el enlace, entra y acepta."""

    def __init__(self, app, usuario):
        self.app = app
        self.usuario = usuario
        self.pedidos: list[str] = []
        self.vuelta: dict[str, str] = {}

    def http(self, **opciones):
        return httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=self.app), base_url=ORIGEN, **opciones
        )

    async def abrir_enlace(self, url):
        async with self.http() as navegador:
            pagina = await navegador.get(url)
            solicitud = parametros(pagina.headers["location"])["solicitud"]
            ingreso = await navegador.post(
                "/auth/login", data={"username": self.usuario, "password": CLAVE}
            )
            decision = await navegador.post(
                "/oauth/consent",
                headers={"Authorization": f"Bearer {ingreso.json()['access_token']}"},
                json={"solicitud": solicitud, "aprobar": True},
            )
            destino = decision.json()["redirect_to"]
            assert destino.startswith(LOCAL)
            self.vuelta = parametros(destino)

    async def volver(self):
        return AuthorizationCodeResult(**self.vuelta)

    async def _anotar(self, pedido):
        self.pedidos.append(pedido.url.path)

    @asynccontextmanager
    async def conectada(self):
        permiso = OAuthClientProvider(
            RECURSO,
            OAuthClientMetadata(client_name=f"App de {self.usuario}", redirect_uris=[LOCAL]),
            Memoria(),
            self.abrir_enlace,
            self.volver,
        )
        async with (
            self.http(auth=permiso, event_hooks={"request": [self._anotar]}) as http,
            Client(streamable_http_client(RECURSO, http_client=http)) as cliente,
        ):
            yield cliente


@pytest.fixture()
def dos_empresas(sesiones):
    with sesiones() as db:
        for numero in (1, 2):
            empresa = Organization(name=f"Empresa {numero}", invitation_code=f"CODIGO-{numero}")
            db.add(empresa)
            db.commit()
            crear_usuario(db, empresa, f"persona{numero}")
            db.add(Truck(plate=f"MARCA{numero}", organization_id=empresa.id))
            db.commit()


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_flujo_completo_con_el_cliente_oficial(mcp_encendido, dos_empresas):
    persona = Persona(mcp_encendido, "persona1")

    async def correr():
        async with mcp_encendido.router.lifespan_context(mcp_encendido), persona.conectada() as c:
            return (await c.list_tools()).tools, await c.call_tool("flota_en_vivo", {})

    herramientas, resultado = asyncio.run(correr())

    assert len(herramientas) == 8
    assert not resultado.is_error
    assert [f["patente"] for f in resultado.structured_content["items"]] == ["MARCA1"]


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_personas_de_empresas_distintas_a_la_vez_no_se_mezclan(mcp_encendido, dos_empresas):
    async def correr():
        async with (
            mcp_encendido.router.lifespan_context(mcp_encendido),
            Persona(mcp_encendido, "persona1").conectada() as una,
            Persona(mcp_encendido, "persona2").conectada() as otra,
        ):
            return await asyncio.gather(
                *(c.call_tool("flota_en_vivo", {}) for _ in range(25) for c in (una, otra))
            )

    resultados = asyncio.run(correr())

    assert [
        [f["patente"] for f in r.structured_content["items"]] for r in resultados
    ] == [["MARCA1"], ["MARCA2"]] * 25


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_el_servidor_declara_su_icono_y_se_puede_descargar(mcp_encendido, dos_empresas):
    persona = Persona(mcp_encendido, "persona1")

    async def correr():
        async with mcp_encendido.router.lifespan_context(mcp_encendido):
            async with persona.conectada() as c:
                iconos = c.server_info.icons
            async with persona.http() as http:
                return iconos, [await http.get(icono.src) for icono in iconos]

    iconos, descargas = asyncio.run(correr())

    assert [(i.src, i.mime_type, i.sizes) for i in iconos] == [
        (f"{ORIGEN}/icons/icon-{n}.png", "image/png", [f"{n}x{n}"]) for n in (192, 512)
    ]
    assert all(r.status_code == 200 for r in descargas)
    assert all(r.headers["content-type"] == "image/png" for r in descargas)
