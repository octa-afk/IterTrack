"""Servidor TCP para equipos Teltonika (Codec 8 / 8E).

Habla con el equipo, autentica por IMEI y entrega los puntos a la misma lógica
de ingesta que usa `POST /devices/ingest`. La transacción de cada paquete es de
este módulo: `ingest_points` no hace commit.
"""

import asyncio
import json
import logging
import ssl
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from source.database.config import settings
from source.gateway.codec import (
    IMEI_ACCEPT,
    IMEI_REJECT,
    AvlPacket,
    AvlRecord,
    CodecError,
    Incomplete,
    build_ack,
    parse_avl_packet,
    parse_imei,
    record_batch_id,
    record_sequence,
    record_to_ingest_point,
)
from source.models.device import Device
from source.models.ingestion import RejectedIngestPoint
from source.services.devices import ingest_points, persist_ingest_alert

logger = logging.getLogger("itertrack.gateway")

# Los equipos mandan este byte suelto como latido; Traccar lo ignora también.
KEEPALIVE = 0xFF
TCP_REJECTED = "tcp_rejected"
NO_GPS_FIX = "no_gps_fix"
_READ_CHUNK = 4096


@dataclass(frozen=True)
class GatewayLimits:
    max_packet_bytes: int = 64 * 1024
    idle_timeout_s: float = 300.0
    max_connections: int = 500
    max_connections_per_ip: int = 20

    @classmethod
    def from_settings(cls) -> "GatewayLimits":
        return cls(
            max_packet_bytes=settings.gateway_max_packet_bytes,
            idle_timeout_s=settings.gateway_idle_timeout_s,
            max_connections=settings.gateway_max_connections,
            max_connections_per_ip=settings.gateway_max_connections_per_ip,
        )


def _store_rejection(
    db: Session, device: Device, *, batch_id: str, sequence: int | None, reason: str, payload: object
) -> None:
    """Guarda un rechazo y lo agrupa en la alerta abierta del equipo.

    Un rechazo ya visto (mismo lote y secuencia) no se repite: el equipo reenvía
    el paquete entero si no recibe el ACK.
    """
    if sequence is not None:
        seen = (
            db.query(RejectedIngestPoint)
            .filter_by(device_id=device.id, batch_id=batch_id, sequence=sequence)
            .first()
        )
        if seen is not None:
            return
    rejected = RejectedIngestPoint(
        device_id=device.id,
        batch_id=batch_id,
        sequence=sequence,
        reason=reason,
        raw_payload=json.dumps(payload, separators=(",", ":"), default=str),
    )
    db.add(rejected)
    persist_ingest_alert(db=db, device=device, reason=reason, rejected_point=rejected)


def authenticate_imei(db: Session, imei: str) -> Device | None:
    """Devuelve el equipo si puede reportar por TCP; si no, registra por qué no.

    Un IMEI que no existe sólo se loguea: no hay equipo ni organización a la que
    atribuir una alerta. Uno que existe pero está revocado o es de otro protocolo
    sí queda como alerta, porque alguien lo está intentando.
    """
    device = db.query(Device).filter(Device.identifier == imei).first()
    if device is None:
        logger.warning("IMEI desconocido rechazado: %s", imei)
        return None
    if device.active and device.protocol == "teltonika":
        return device
    reason = "inactivo" if not device.active else f"protocolo {device.protocol}"
    now = datetime.now(UTC)
    _store_rejection(
        db,
        device,
        batch_id="tcp-greeting",
        sequence=int(now.timestamp()),
        reason=TCP_REJECTED,
        payload={"imei": imei, "motivo": reason},
    )
    db.commit()
    return None


def process_packet(db: Session, device: Device, records: list[AvlRecord]) -> None:
    """Ingresa los registros de un paquete y confirma la transacción.

    Los registros sin fix GPS se rechazan como `no_gps_fix`: dibujarlos pondría el
    camión en 0,0. Los demás van por `ingest_points`, agrupados por día porque el
    lote de Teltonika se deriva de la fecha del registro.
    """
    by_batch: dict[str, list[AvlRecord]] = {}
    for record in records:
        if not record.has_fix:
            _store_rejection(
                db,
                device,
                batch_id=record_batch_id(record),
                sequence=record_sequence(record),
                reason=NO_GPS_FIX,
                payload={
                    "lat": record.latitude,
                    "long": record.longitude,
                    "satellites": record.satellites,
                    "timestamp_ms": record.timestamp_ms,
                },
            )
            continue
        by_batch.setdefault(record_batch_id(record), []).append(record)
    for batch_id, batch in by_batch.items():
        ingest_points(db, device, batch_id, [record_to_ingest_point(r) for r in batch])
    db.commit()


class _Connections:
    """Cuenta conexiones abiertas, en total y por IP."""

    def __init__(self, limits: GatewayLimits) -> None:
        self._limits = limits
        self._total = 0
        self._per_ip: Counter[str] = Counter()

    def acquire(self, ip: str) -> bool:
        if (
            self._total >= self._limits.max_connections
            or self._per_ip[ip] >= self._limits.max_connections_per_ip
        ):
            return False
        self._total += 1
        self._per_ip[ip] += 1
        return True

    def release(self, ip: str) -> None:
        self._total -= 1
        self._per_ip[ip] -= 1
        if self._per_ip[ip] <= 0:
            del self._per_ip[ip]


def _strip_keepalive(buf: bytearray) -> None:
    while buf and buf[0] == KEEPALIVE:
        del buf[0]


def _with_session(session_factory: Callable[[], Session], fn: Callable[[Session], object]):
    """Corre `fn` con una sesión propia: la base es sincrónica y va en un hilo."""
    db = session_factory()
    try:
        return fn(db)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


async def handle_connection(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    *,
    session_factory: Callable[[], Session],
    limits: GatewayLimits,
    connections: _Connections,
) -> None:
    peer = writer.get_extra_info("peername")
    ip = peer[0] if peer else "?"
    if not connections.acquire(ip):
        logger.warning("Conexión rechazada por límite: %s", ip)
        writer.close()
        return
    try:
        await _serve_device(reader, writer, session_factory, limits, ip)
    except (CodecError, TimeoutError, ConnectionError) as exc:
        logger.info("Conexión de %s cerrada: %s", ip, exc or type(exc).__name__)
    except Exception:
        # No se responde ACK: el equipo reenvía el paquete.
        logger.exception("Error procesando la conexión de %s", ip)
    finally:
        connections.release(ip)
        writer.close()
        try:
            await writer.wait_closed()
        except (ConnectionError, OSError):
            pass


async def _read(reader: asyncio.StreamReader, buf: bytearray, timeout: float) -> None:
    chunk = await asyncio.wait_for(reader.read(_READ_CHUNK), timeout)
    if not chunk:
        raise ConnectionError("el equipo cerró la conexión")
    buf.extend(chunk)


async def _serve_device(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    session_factory: Callable[[], Session],
    limits: GatewayLimits,
    ip: str,
) -> None:
    buf = bytearray()
    device_id: int | None = None
    while True:
        _strip_keepalive(buf)
        if device_id is None:
            greeting = parse_imei(bytes(buf)) if buf else Incomplete(1)
            if isinstance(greeting, Incomplete):
                await _read(reader, buf, limits.idle_timeout_s)
                continue
            del buf[: greeting.consumed]
            device = await asyncio.to_thread(
                _with_session, session_factory, _authenticate(greeting.imei)
            )
            if device is None:
                writer.write(IMEI_REJECT)
                await writer.drain()
                return
            device_id = device
            writer.write(IMEI_ACCEPT)
            await writer.drain()
            continue

        packet = parse_avl_packet(bytes(buf), limits.max_packet_bytes) if buf else Incomplete(1)
        if isinstance(packet, Incomplete):
            await _read(reader, buf, limits.idle_timeout_s)
            continue
        del buf[: packet.consumed]
        await asyncio.to_thread(_with_session, session_factory, _ingest(device_id, packet))
        writer.write(build_ack(len(packet.records)))
        await writer.drain()


def _authenticate(imei: str) -> Callable[[Session], int | None]:
    def run(db: Session) -> int | None:
        device = authenticate_imei(db, imei)
        return device.id if device is not None else None

    return run


def _ingest(device_id: int, packet: AvlPacket) -> Callable[[Session], None]:
    def run(db: Session) -> None:
        device = db.get(Device, device_id)
        if device is None or not device.active:
            raise ConnectionError("el equipo fue revocado durante la conexión")
        process_packet(db, device, packet.records)

    return run


def build_ssl_context(cert_file: str, key_file: str) -> ssl.SSLContext:
    """Contexto TLS del lado servidor: sólo cifra y prueba identidad al equipo.

    No pide ni valida un certificado de cliente (eso seguiría siendo el IMEI):
    es TLS para que el canal no viaje en texto plano, no autenticación mutua.
    Un certificado autofirmado alcanza, porque quien lo valida es el equipo
    Teltonika (con el cert cargado en su Security tab), no un browser.
    """
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert_file, key_file)
    return context


async def serve(
    host: str,
    port: int,
    *,
    session_factory: Callable[[], Session],
    limits: GatewayLimits | None = None,
    ssl_context: ssl.SSLContext | None = None,
) -> asyncio.Server:
    """Abre el servidor; el llamador decide cuándo cerrarlo.

    `ssl_context` es opcional y no se arma acá a partir de `settings`: quien
    llama (normalmente `__main__.py`) decide si hay TLS y con qué certificado,
    así los tests siguen levantando un servidor en texto plano sin tocar nada.
    """
    limits = limits or GatewayLimits.from_settings()
    connections = _Connections(limits)

    async def on_connect(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await handle_connection(
            reader, writer, session_factory=session_factory, limits=limits, connections=connections
        )

    return await asyncio.start_server(on_connect, host, port, ssl=ssl_context)
