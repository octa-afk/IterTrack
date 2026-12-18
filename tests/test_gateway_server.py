"""Servidor TCP de Teltonika, con sockets reales contra la base de los tests."""

import asyncio
import ssl
import struct
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func
from sqlalchemy.orm import Session, sessionmaker

from source.gateway.codec import (
    CODEC_8E,
    IMEI_ACCEPT,
    IMEI_REJECT,
    AvlRecord,
    encode_avl_packet,
)
from source.gateway.server import GatewayLimits, serve
from source.models.alert import Alert
from source.models.ingestion import IngestedPoint, RejectedIngestPoint
from source.services.devices import provision_device

IMEI = "356307042441013"


def _record(**over: object) -> AvlRecord:
    base: dict[str, object] = {
        "timestamp_ms": 1_700_000_000_123,
        "priority": 1,
        "longitude": -64.1888125,
        "latitude": -31.4200833,
        "altitude": 0,
        "heading": 270,
        "satellites": 9,
        "speed_kmh": 47,
        "event_io_id": 0,
        "io": {239: 1, 66: 12345},
    }
    base.update(over)
    return AvlRecord(**base)  # type: ignore[arg-type]


_encode = encode_avl_packet


def _greeting(imei: str = IMEI) -> bytes:
    return struct.pack(">H", len(imei)) + imei.encode()


def _now_ms(offset_s: int = 1) -> int:
    # El punto debe caer dentro de la asignación (que arranca ahora) y no en el futuro.
    return int((datetime.now(UTC) + timedelta(seconds=offset_s)).timestamp() * 1000)


async def _run(limits: GatewayLimits, scenario, session_factory, ssl_context=None):
    server = await serve(
        "127.0.0.1", 0, session_factory=session_factory, limits=limits, ssl_context=ssl_context
    )
    port = server.sockets[0].getsockname()[1]
    try:
        return await scenario(port)
    finally:
        server.close()
        await server.wait_closed()


@pytest.fixture()
def run(db_session):
    """Corre un escenario contra un servidor real que usa la base de los tests."""
    factory = sessionmaker(bind=db_session.get_bind())

    def _go(scenario, ssl_context=None, **limits):
        return asyncio.run(_run(GatewayLimits(**limits), scenario, factory, ssl_context))

    return _go


async def _connect(port: int):
    return await asyncio.open_connection("127.0.0.1", port)


async def _closed(reader: asyncio.StreamReader) -> bool:
    return await asyncio.wait_for(reader.read(1), 2) == b""


def _teltonika_device(db_session, truck, imei: str = IMEI) -> None:
    provision_device(db_session, imei, truck.id, protocol="teltonika")
    db_session.commit()


def _count(db_session, model) -> int:
    db_session.expire_all()
    return db_session.query(func.count(model.id)).scalar()


def test_flujo_feliz_guarda_los_puntos_y_responde_el_ack(db_session, test_truck, run):
    _teltonika_device(db_session, test_truck)
    frame = _encode(
        [_record(timestamp_ms=_now_ms(1)), _record(timestamp_ms=_now_ms(2), speed_kmh=60)]
    )

    async def scenario(port):
        reader, writer = await _connect(port)
        writer.write(_greeting())
        assert await reader.readexactly(1) == IMEI_ACCEPT
        writer.write(frame)
        ack = await reader.readexactly(4)
        writer.close()
        return ack

    assert run(scenario) == struct.pack(">I", 2)
    assert _count(db_session, IngestedPoint) == 2


def test_un_paquete_reenviado_no_duplica_puntos(db_session, test_truck, run):
    _teltonika_device(db_session, test_truck)
    frame = _encode([_record(timestamp_ms=_now_ms())])

    async def scenario(port):
        reader, writer = await _connect(port)
        writer.write(_greeting())
        await reader.readexactly(1)
        acks = []
        for _ in range(2):
            writer.write(frame)
            acks.append(await reader.readexactly(4))
        writer.close()
        return acks

    assert run(scenario) == [struct.pack(">I", 1)] * 2
    assert _count(db_session, IngestedPoint) == 1


def test_imei_desconocido_se_rechaza_y_se_cierra(db_session, test_truck, run):
    async def scenario(port):
        reader, writer = await _connect(port)
        writer.write(_greeting("999999999999999"))
        answer = await reader.readexactly(1)
        closed = await _closed(reader)
        writer.close()
        return answer, closed

    assert run(scenario) == (IMEI_REJECT, True)
    assert _count(db_session, Alert) == 0


def test_equipo_http_no_puede_usar_el_gateway_y_deja_alerta(db_session, test_truck, run):
    provision_device(db_session, IMEI, test_truck.id)  # protocolo http
    db_session.commit()

    async def scenario(port):
        reader, writer = await _connect(port)
        writer.write(_greeting())
        answer = await reader.readexactly(1)
        writer.close()
        return answer

    assert run(scenario) == IMEI_REJECT
    alert = db_session.query(Alert).one()
    assert alert.problem_type == "tcp_rejected"


def test_equipo_revocado_se_rechaza(db_session, test_truck, run):
    from source.services.devices import revoke_device

    _teltonika_device(db_session, test_truck)
    from source.models.device import Device

    revoke_device(db_session, db_session.query(Device).one().id)
    db_session.commit()

    async def scenario(port):
        reader, writer = await _connect(port)
        writer.write(_greeting())
        answer = await reader.readexactly(1)
        writer.close()
        return answer

    assert run(scenario) == IMEI_REJECT
    assert db_session.query(Alert).one().problem_type == "tcp_rejected"


def test_registro_sin_fix_se_rechaza_pero_se_confirma(db_session, test_truck, run):
    _teltonika_device(db_session, test_truck)
    sin_fix = _record(timestamp_ms=_now_ms(), satellites=0, latitude=0.0, longitude=0.0)

    async def scenario(port):
        reader, writer = await _connect(port)
        writer.write(_greeting())
        await reader.readexactly(1)
        writer.write(_encode([sin_fix]))
        ack = await reader.readexactly(4)
        writer.close()
        return ack

    assert run(scenario) == struct.pack(">I", 1)
    assert _count(db_session, IngestedPoint) == 0
    assert db_session.query(RejectedIngestPoint).one().reason == "no_gps_fix"
    assert db_session.query(Alert).one().problem_type == "no_gps_fix"


def test_coordenada_fuera_de_rango_es_rechazo_de_dominio_y_se_confirma(db_session, test_truck, run):
    _teltonika_device(db_session, test_truck)
    # 0x7FFFFFFF en Traccar es «sin ubicación»: acá no puede llegar a la flota.
    fuera = _record(timestamp_ms=_now_ms(), latitude=214.7483647)

    async def scenario(port):
        reader, writer = await _connect(port)
        writer.write(_greeting())
        await reader.readexactly(1)
        writer.write(_encode([fuera]))
        ack = await reader.readexactly(4)
        writer.close()
        return ack

    assert run(scenario) == struct.pack(">I", 1)
    assert _count(db_session, IngestedPoint) == 0
    assert db_session.query(RejectedIngestPoint).one().reason == "invalid_point"


def test_crc_invalido_cierra_sin_ack(db_session, test_truck, run):
    _teltonika_device(db_session, test_truck)
    frame = bytearray(_encode([_record(timestamp_ms=_now_ms())]))
    frame[-1] ^= 0xFF

    async def scenario(port):
        reader, writer = await _connect(port)
        writer.write(_greeting())
        await reader.readexactly(1)
        writer.write(bytes(frame))
        rest = await asyncio.wait_for(reader.read(), 2)
        writer.close()
        return rest

    assert run(scenario) == b""
    assert _count(db_session, IngestedPoint) == 0


def test_keepalive_ff_antes_del_saludo_se_ignora(db_session, test_truck, run):
    _teltonika_device(db_session, test_truck)

    async def scenario(port):
        reader, writer = await _connect(port)
        writer.write(b"\xff" + _greeting())
        answer = await reader.readexactly(1)
        writer.close()
        return answer

    assert run(scenario) == IMEI_ACCEPT


def test_paquete_partido_en_varios_segmentos(db_session, test_truck, run):
    _teltonika_device(db_session, test_truck)
    frame = _encode([_record(timestamp_ms=_now_ms())], CODEC_8E)

    async def scenario(port):
        reader, writer = await _connect(port)
        writer.write(_greeting()[:5])
        await writer.drain()
        await asyncio.sleep(0.05)
        writer.write(_greeting()[5:])
        await reader.readexactly(1)
        for i in range(0, len(frame), 7):
            writer.write(frame[i : i + 7])
            await writer.drain()
        ack = await reader.readexactly(4)
        writer.close()
        return ack

    assert run(scenario) == struct.pack(">I", 1)
    assert _count(db_session, IngestedPoint) == 1


def test_limite_de_conexiones_por_ip(db_session, test_truck, run):
    async def scenario(port):
        _, first = await _connect(port)
        await asyncio.sleep(0.05)
        reader, second = await _connect(port)
        closed = await _closed(reader)
        first.close()
        second.close()
        return closed

    assert run(scenario, max_connections_per_ip=1) is True


def test_conexion_inactiva_se_corta(db_session, test_truck, run):
    async def scenario(port):
        reader, writer = await _connect(port)  # abre el socket y no saluda
        closed = await _closed(reader)
        writer.close()
        return closed

    assert run(scenario, idle_timeout_s=0.2) is True


def test_paquete_mas_grande_que_el_limite_se_corta(db_session, test_truck, run):
    _teltonika_device(db_session, test_truck)

    async def scenario(port):
        reader, writer = await _connect(port)
        writer.write(_greeting())
        await reader.readexactly(1)
        writer.write(b"\x00\x00\x00\x00" + struct.pack(">I", 10_000_000))
        closed = await _closed(reader)
        writer.close()
        return closed

    assert run(scenario, max_packet_bytes=1024) is True


# --- Casos de borde: S3, S5, S7, S8b, S9 ---------------------------------------


async def _saludar(port: int):
    reader, writer = await _connect(port)
    writer.write(_greeting())
    assert await reader.readexactly(1) == IMEI_ACCEPT
    return reader, writer


def test_falla_de_base_cierra_sin_ack_y_hace_rollback(db_session, test_truck, run, monkeypatch):
    """S7: si la base falla no hay ACK (el equipo reenvía) y la sesión se revierte.

    Se verifica el `rollback` y no el contenido de la tabla: `ingest_points` usa
    SAVEPOINT y `pysqlite` no los revierte como Postgres, así que en SQLite el
    punto sobreviviría aunque el gateway haga lo correcto.
    """
    import source.gateway.server as server_module

    def ingesta_que_falla(db, device, batch_id, raw_points):
        raise RuntimeError("la base se cayó")

    rollbacks: list[int] = []
    real_rollback = Session.rollback

    def contar_rollback(self):
        rollbacks.append(1)
        return real_rollback(self)

    monkeypatch.setattr(server_module, "ingest_points", ingesta_que_falla)
    monkeypatch.setattr(Session, "rollback", contar_rollback)
    _teltonika_device(db_session, test_truck)

    async def scenario(port):
        reader, writer = await _saludar(port)
        writer.write(_encode([_record(timestamp_ms=_now_ms())]))
        rest = await asyncio.wait_for(reader.read(), 2)
        writer.close()
        return rest

    assert run(scenario) == b""  # cierra sin mandar el ACK
    assert rollbacks, "la sesión de la conexión no se revirtió"


def test_limite_total_de_conexiones(db_session, test_truck, run):
    """S9: aunque cada IP esté dentro de su cupo, el total también tiene techo."""

    async def scenario(port):
        _, first = await _connect(port)
        await asyncio.sleep(0.05)
        reader, second = await _connect(port)
        closed = await _closed(reader)
        first.close()
        second.close()
        return closed

    assert run(scenario, max_connections=1, max_connections_per_ip=20) is True


def test_keepalive_ff_entre_paquetes_se_ignora(db_session, test_truck, run):
    """S8b: el latido 0xFF también puede llegar con la sesión ya abierta."""
    _teltonika_device(db_session, test_truck)

    async def scenario(port):
        reader, writer = await _saludar(port)
        writer.write(_encode([_record(timestamp_ms=_now_ms(1))]))
        first = await reader.readexactly(4)
        writer.write(b"\xff" + _encode([_record(timestamp_ms=_now_ms(2))]))
        second = await reader.readexactly(4)
        writer.close()
        return first, second

    assert run(scenario) == (struct.pack(">I", 1), struct.pack(">I", 1))
    assert _count(db_session, IngestedPoint) == 2


def test_punto_sin_asignacion_se_rechaza_y_se_confirma(db_session, test_truck, run):
    """S5/S7: un punto anterior a la asignación es `no_assignment` y igual se confirma."""
    _teltonika_device(db_session, test_truck)
    antes_de_asignar = _record(timestamp_ms=1_700_000_000_123)

    async def scenario(port):
        reader, writer = await _saludar(port)
        writer.write(_encode([antes_de_asignar]))
        ack = await reader.readexactly(4)
        writer.close()
        return ack

    assert run(scenario) == struct.pack(">I", 1)
    assert _count(db_session, IngestedPoint) == 0
    assert db_session.query(RejectedIngestPoint).one().reason == "no_assignment"
    assert db_session.query(Alert).one().problem_type == "no_assignment"


@pytest.mark.parametrize(
    "timestamp_ms",
    [_now_ms(3600), 0],
    ids=["en el futuro", "1970 (reloj sin sincronizar)"],
)
def test_timestamp_inverosimil_no_entra_a_la_flota(db_session, test_truck, run, timestamp_ms):
    _teltonika_device(db_session, test_truck)

    async def scenario(port):
        reader, writer = await _saludar(port)
        writer.write(_encode([_record(timestamp_ms=timestamp_ms)]))
        ack = await reader.readexactly(4)
        writer.close()
        return ack

    assert run(scenario) == struct.pack(">I", 1)
    assert _count(db_session, IngestedPoint) == 0
    assert _count(db_session, RejectedIngestPoint) == 1


def test_rechazo_reenviado_no_se_duplica(db_session, test_truck, run):
    """Un paquete sin fix reenviado tras perder el ACK deja un solo rechazo."""
    _teltonika_device(db_session, test_truck)
    sin_fix = _record(timestamp_ms=_now_ms(), satellites=0, latitude=0.0, longitude=0.0)
    frame = _encode([sin_fix])

    async def scenario(port):
        reader, writer = await _saludar(port)
        acks = []
        for _ in range(2):
            writer.write(frame)
            acks.append(await reader.readexactly(4))
        writer.close()
        return acks

    assert run(scenario) == [struct.pack(">I", 1)] * 2
    assert _count(db_session, RejectedIngestPoint) == 1


def test_equipo_revocado_a_mitad_de_conexion_se_corta_sin_ack(db_session, test_truck, run):
    from source.models.device import Device
    from source.services.devices import revoke_device

    _teltonika_device(db_session, test_truck)

    async def scenario(port):
        reader, writer = await _saludar(port)
        revoke_device(db_session, db_session.query(Device).one().id)
        db_session.commit()
        writer.write(_encode([_record(timestamp_ms=_now_ms())]))
        rest = await asyncio.wait_for(reader.read(), 2)
        writer.close()
        return rest

    assert run(scenario) == b""
    assert _count(db_session, IngestedPoint) == 0


def test_paquete_con_cero_registros_se_confirma_con_ack_cero(db_session, test_truck, run):
    from source.gateway.codec import frame_packet

    _teltonika_device(db_session, test_truck)

    async def scenario(port):
        reader, writer = await _saludar(port)
        writer.write(frame_packet(bytes([8, 0, 0])))  # codec 8, N=0, N=0
        ack = await reader.readexactly(4)
        writer.close()
        return ack

    assert run(scenario) == struct.pack(">I", 0)
    assert _count(db_session, IngestedPoint) == 0


# --- TLS: el IMEI no es secreto, así que el canal cifrado es la defensa real --


def _self_signed_cert(tmp_path):
    """Certificado autofirmado sólo para el test: lo valida el equipo, no un CA público."""
    from datetime import timedelta

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "itertrack-gateway-test")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(minutes=10))
        .sign(key, hashes.SHA256())
    )
    cert_path = tmp_path / "gateway-test.pem"
    key_path = tmp_path / "gateway-test.key"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return str(cert_path), str(key_path)


def _client_tls_context():
    """Como el equipo real: confía en el certificado que se le cargó a mano, no en una CA pública."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


def test_tls_cifra_el_canal_y_el_flujo_sigue_funcionando(db_session, test_truck, run, tmp_path):
    from source.gateway.server import build_ssl_context

    cert_path, key_path = _self_signed_cert(tmp_path)
    server_ctx = build_ssl_context(cert_path, key_path)
    _teltonika_device(db_session, test_truck)

    async def scenario(port):
        reader, writer = await asyncio.open_connection(
            "127.0.0.1", port, ssl=_client_tls_context()
        )
        writer.write(_greeting())
        assert await reader.readexactly(1) == IMEI_ACCEPT
        writer.write(_encode([_record(timestamp_ms=_now_ms())]))
        ack = await reader.readexactly(4)
        writer.close()
        return ack

    assert run(scenario, ssl_context=server_ctx) == struct.pack(">I", 1)
    assert _count(db_session, IngestedPoint) == 1


def test_tls_rechaza_un_cliente_en_texto_plano(db_session, test_truck, run, tmp_path):
    """Con TLS activado ya no hay puerto mixto: el saludo en claro no completa el handshake."""
    from source.gateway.server import build_ssl_context

    cert_path, key_path = _self_signed_cert(tmp_path)
    server_ctx = build_ssl_context(cert_path, key_path)
    _teltonika_device(db_session, test_truck)

    async def scenario(port):
        reader, writer = await _connect(port)
        writer.write(_greeting())
        closed = await _closed(reader)
        writer.close()
        return closed

    assert run(scenario, ssl_context=server_ctx) is True
    assert _count(db_session, IngestedPoint) == 0
