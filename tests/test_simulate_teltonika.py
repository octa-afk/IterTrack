"""Simulador con `--transport teltonika`: emite Codec 8E por TCP al gateway."""

import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import func
from sqlalchemy.orm import sessionmaker

from scripts.simulate_trucks import (
    SIMULATED_DEVICE_PREFIX,
    constructor_de_sender_teltonika,
    identificador_simulado,
    preparar_dispositivo,
)
from source.gateway.server import GatewayLimits, serve
from source.models.ingestion import IngestedPoint
from source.services.devices import provision_device


def test_identificador_http_conserva_el_prefijo_de_siempre():
    assert identificador_simulado(7) == f"{SIMULATED_DEVICE_PREFIX}-007"
    assert identificador_simulado(7, "http") == f"{SIMULATED_DEVICE_PREFIX}-007"


def test_identificador_teltonika_es_un_imei_de_15_digitos_por_camion():
    imei = identificador_simulado(7, "teltonika")
    assert len(imei) == 15 and imei.isascii() and imei.isdigit()
    assert imei != identificador_simulado(8, "teltonika")


def test_preparar_dispositivo_teltonika_aprovisiona_con_su_protocolo(monkeypatch):
    recibido: dict[str, str] = {}

    def fake_aprovisionar(identifier, truck_id, _headers, transport="http"):
        recibido.update(identifier=identifier, transport=transport)
        return "tok"

    monkeypatch.setattr("scripts.simulate_trucks.listar_dispositivos", lambda _h: [])
    monkeypatch.setattr("scripts.simulate_trucks._aprovisionar", fake_aprovisionar)

    assert preparar_dispositivo(1, {}, transport="teltonika") == "tok"
    assert recibido == {"identifier": identificador_simulado(1, "teltonika"), "transport": "teltonika"}


def test_preparar_dispositivo_teltonika_no_pisa_a_un_dispositivo_http_sin_force(monkeypatch):
    ocupante = {
        "id": 3,
        "identifier": identificador_simulado(1, "http"),
        "active": True,
        "assignment": {"truck_id": 1, "valid_from": "2026-10-23T00:00:00+00:00"},
    }
    monkeypatch.setattr("scripts.simulate_trucks.listar_dispositivos", lambda _h: [ocupante])
    monkeypatch.setattr(
        "scripts.simulate_trucks._revocar", lambda *a: (_ for _ in ()).throw(AssertionError)
    )

    assert preparar_dispositivo(1, {}, transport="teltonika") is None


async def _con_gateway(db_session, scenario):
    factory = sessionmaker(bind=db_session.get_bind())
    server = await serve("127.0.0.1", 0, session_factory=factory, limits=GatewayLimits())
    port = server.sockets[0].getsockname()[1]
    try:
        return await scenario(port)
    finally:
        server.close()
        await server.wait_closed()


def _puntos(db_session) -> int:
    db_session.expire_all()
    return db_session.query(func.count(IngestedPoint.id)).scalar()


def test_el_sender_llega_hasta_la_base_por_el_gateway(db_session, test_truck):
    imei = identificador_simulado(test_truck.id, "teltonika")
    provision_device(db_session, imei, test_truck.id, protocol="teltonika")
    db_session.commit()
    ahora = datetime.now(UTC)

    async def scenario(port):
        enviar = constructor_de_sender_teltonika(imei, "127.0.0.1", port)
        # Dos puntos por la misma conexión: se reutiliza el saludo.
        return [
            await asyncio.to_thread(
                enviar, -31.42, -64.18, 40.0, 90.0, ahora + timedelta(seconds=i)
            )
            for i in (1, 2)
        ]

    assert asyncio.run(_con_gateway(db_session, scenario)) == [True, True]
    assert _puntos(db_session) == 2


def test_el_sender_informa_el_rechazo_y_reaprovisiona_una_vez(db_session, test_truck):
    imei = identificador_simulado(test_truck.id, "teltonika")  # sin aprovisionar
    llamadas = []

    def on_rejected():
        llamadas.append(1)
        # La demo recrea el dispositivo al recuperar; acá se aprovisiona de verdad.
        provision_device(db_session, imei, test_truck.id, protocol="teltonika")
        db_session.commit()
        return "ok"

    async def scenario(port):
        enviar = constructor_de_sender_teltonika(imei, "127.0.0.1", port, on_rejected=on_rejected)
        return await asyncio.to_thread(
            enviar, -31.42, -64.18, 40.0, 90.0, datetime.now(UTC) + timedelta(seconds=1)
        )

    assert asyncio.run(_con_gateway(db_session, scenario)) is True
    assert llamadas == [1]
    assert _puntos(db_session) == 1


def test_el_sender_sin_recuperacion_devuelve_false_si_rechazan_el_imei(db_session, test_truck):
    async def scenario(port):
        enviar = constructor_de_sender_teltonika("860000000000999", "127.0.0.1", port)
        return await asyncio.to_thread(
            enviar, -31.42, -64.18, 40.0, 90.0, datetime.now(UTC)
        )

    assert asyncio.run(_con_gateway(db_session, scenario)) is False
