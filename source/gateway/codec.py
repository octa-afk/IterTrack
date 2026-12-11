"""Decodificador puro de Teltonika Codec 8 / Codec 8 Extended.

Bytes -> estructuras. Sin red, sin base de datos y sin SQLAlchemy: el servidor
(`source/gateway/server.py`) decide qué hacer con lo decodificado.

Todo es big-endian. Un buffer incompleto no es un error: las funciones de parseo
devuelven `Incomplete` con los bytes que faltan como mínimo, para que el
llamador siga leyendo del socket. Una trama inválida lanza `CodecError`.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

CODEC_8 = 0x08
CODEC_8E = 0x8E

IMEI_LENGTH = 15
IMEI_ACCEPT = b"\x01"
IMEI_REJECT = b"\x00"

# Campo de datos mínimo: codec id + N + N final (cero registros).
MIN_DATA_LENGTH = 3
DEFAULT_MAX_DATA_LENGTH = 64 * 1024
# Último instante que datetime representa (9999-12-31T23:59:59.999Z), en ms.
_MAX_TIMESTAMP_MS = 253_402_300_799_999

_MS_PER_DAY = 86_400_000


class CodecError(Exception):
    """Trama malformada: el servidor debe cerrar la conexión sin responder."""


@dataclass(frozen=True)
class Incomplete:
    """El buffer no alcanza; `needed` es lo que falta como mínimo."""

    needed: int


@dataclass(frozen=True)
class ImeiGreeting:
    imei: str
    consumed: int


@dataclass(frozen=True)
class AvlRecord:
    timestamp_ms: int
    priority: int
    longitude: float
    latitude: float
    altitude: int
    heading: int
    satellites: int
    speed_kmh: int
    event_io_id: int
    # id -> int (1/2/4/8 bytes) o bytes (grupo NX de Codec 8E).
    io: dict[int, int | bytes] = field(default_factory=dict)

    @property
    def recorded_at(self) -> datetime:
        return datetime.fromtimestamp(self.timestamp_ms / 1000, tz=UTC)

    @property
    def has_fix(self) -> bool:
        """False si el equipo no tenía fix; el servidor lo rechaza (`no_gps_fix`)."""
        if self.satellites == 0:
            return False
        return not (self.latitude == 0 and self.longitude == 0)


@dataclass(frozen=True)
class AvlPacket:
    codec_id: int
    records: list[AvlRecord]
    consumed: int


def crc16_ibm(data: bytes) -> int:
    """CRC-16/IBM (polinomio 0xA001 reflejado, inicial 0)."""
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def parse_imei(buf: bytes) -> ImeiGreeting | Incomplete:
    """Saludo: uint16 largo + IMEI ASCII (15 dígitos)."""
    if len(buf) < 2:
        return Incomplete(2 - len(buf))
    (length,) = struct.unpack_from(">H", buf, 0)
    if length != IMEI_LENGTH:
        raise CodecError(f"largo de IMEI inválido: {length}")
    total = 2 + length
    if len(buf) < total:
        return Incomplete(total - len(buf))
    raw = bytes(buf[2:total])
    if not (raw.isascii() and raw.isdigit()):
        raise CodecError("el IMEI debe ser de 15 dígitos")
    return ImeiGreeting(imei=raw.decode("ascii"), consumed=total)


def build_ack(n: int) -> bytes:
    """Respuesta al paquete AVL: uint32 con la cantidad de registros aceptados."""
    return struct.pack(">I", n)


class _Reader:
    def __init__(self, data: bytes) -> None:
        self._data = data
        self._pos = 0

    @property
    def remaining(self) -> int:
        return len(self._data) - self._pos

    def take(self, n: int) -> bytes:
        if n > self.remaining:
            raise CodecError("registro AVL truncado")
        chunk = self._data[self._pos : self._pos + n]
        self._pos += n
        return chunk

    def unpack(self, fmt: str) -> tuple[Any, ...]:
        return struct.unpack(fmt, self.take(struct.calcsize(fmt)))

    def uint(self, n: int) -> int:
        return int.from_bytes(self.take(n), "big")


def _read_io(reader: _Reader, extended: bool) -> tuple[int, dict[int, int | bytes]]:
    width = 2 if extended else 1  # ancho de ids, contadores y evento
    event_id = reader.uint(width)
    reader.uint(width)  # total de elementos; los grupos traen la cuenta real
    io: dict[int, int | bytes] = {}
    for value_size in (1, 2, 4, 8):
        for _ in range(reader.uint(width)):
            io_id = reader.uint(width)
            io[io_id] = reader.uint(value_size)
    if extended:
        for _ in range(reader.uint(2)):
            io_id = reader.uint(2)
            io[io_id] = bytes(reader.take(reader.uint(2)))
    return event_id, io


def _read_record(reader: _Reader, extended: bool) -> AvlRecord:
    timestamp_ms, priority, lng, lat, altitude, heading, satellites, speed = reader.unpack(
        ">QBiihHBH"
    )
    # Un timestamp que datetime no puede representar rompería recorded_at fuera
    # del parser: se corta acá, donde el error ya es de dominio.
    if timestamp_ms > _MAX_TIMESTAMP_MS:
        raise CodecError(f"timestamp fuera de rango: {timestamp_ms}")
    event_id, io = _read_io(reader, extended)
    return AvlRecord(
        timestamp_ms=timestamp_ms,
        priority=priority,
        longitude=lng / 1e7,
        latitude=lat / 1e7,
        altitude=altitude,
        heading=heading,
        satellites=satellites,
        speed_kmh=speed,
        event_io_id=event_id,
        io=io,
    )


def parse_avl_packet(
    buf: bytes, max_data_length: int = DEFAULT_MAX_DATA_LENGTH
) -> AvlPacket | Incomplete:
    """Decodifica un paquete AVL al comienzo de `buf`.

    El preámbulo y el largo se validan apenas llegan, antes de esperar el resto,
    para no retener memoria por un largo absurdo.
    """
    if any(buf[:4]):
        raise CodecError("preámbulo distinto de cero")
    if len(buf) < 8:
        return Incomplete(8 - len(buf))
    (data_length,) = struct.unpack_from(">I", buf, 4)
    if not MIN_DATA_LENGTH <= data_length <= max_data_length:
        raise CodecError(f"largo del campo de datos fuera de rango: {data_length}")
    total = 8 + data_length + 4
    if len(buf) < total:
        return Incomplete(total - len(buf))

    data = bytes(buf[8 : 8 + data_length])
    (expected_crc,) = struct.unpack_from(">I", buf, 8 + data_length)
    if crc16_ibm(data) != expected_crc:
        raise CodecError("CRC inválido")

    codec_id = data[0]
    if codec_id not in (CODEC_8, CODEC_8E):
        raise CodecError(f"codec desconocido: 0x{codec_id:02X}")
    count, final_count = data[1], data[-1]
    if count != final_count:
        raise CodecError(f"N inicial ({count}) distinto del final ({final_count})")

    reader = _Reader(data[2:-1])
    extended = codec_id == CODEC_8E
    records = [_read_record(reader, extended) for _ in range(count)]
    if reader.remaining:
        raise CodecError("bytes sobrantes después de los registros")
    return AvlPacket(codec_id=codec_id, records=records, consumed=total)


def record_batch_id(record: AvlRecord) -> str:
    """`batch_id` derivado del timestamp (S4): un paquete reenviado repite la clave."""
    return "tlt:" + record.recorded_at.strftime("%Y-%m-%d")


def record_sequence(record: AvlRecord) -> int:
    """Milisegundos desde la medianoche UTC (< 86 400 000, entra en un Integer)."""
    return record.timestamp_ms % _MS_PER_DAY


def record_to_ingest_point(record: AvlRecord) -> dict[str, Any]:
    """Dict con los campos de `DeviceIngestPoint`.

    No valida ni decide sobre el fix: `has_fix` queda para el servidor y los
    rangos para el esquema.
    """
    return {
        "sequence": record_sequence(record),
        "lat": record.latitude,
        "long": record.longitude,
        "speed": float(record.speed_kmh),
        "heading": float(record.heading),
        "recorded_at": record.recorded_at,
    }


# --- Encoder ---------------------------------------------------------------
# Lo usan el simulador (`--transport teltonika`) y los tests: el equipo real
# es quien codifica en producción, el servidor sólo decodifica.


def frame_packet(data: bytes) -> bytes:
    """Envuelve el campo de datos con preámbulo, largo y CRC."""
    return (
        b"\x00\x00\x00\x00"
        + struct.pack(">I", len(data))
        + data
        + struct.pack(">I", crc16_ibm(data))
    )


def _size_of(value: int) -> int:
    for size in (1, 2, 4, 8):
        if value < 1 << (size * 8):
            return size
    raise ValueError(value)


def encode_record(rec: AvlRecord, extended: bool) -> bytes:
    out = struct.pack(
        ">QBiihHBH",
        rec.timestamp_ms,
        rec.priority,
        round(rec.longitude * 1e7),
        round(rec.latitude * 1e7),
        rec.altitude,
        rec.heading,
        rec.satellites,
        rec.speed_kmh,
    )
    width = 2 if extended else 1
    fixed = {
        size: {k: v for k, v in rec.io.items() if isinstance(v, int) and _size_of(v) == size}
        for size in (1, 2, 4, 8)
    }
    nx = {k: v for k, v in rec.io.items() if isinstance(v, bytes)}
    total = sum(len(g) for g in fixed.values()) + len(nx)
    out += rec.event_io_id.to_bytes(width, "big") + total.to_bytes(width, "big")
    for size, group in fixed.items():
        out += len(group).to_bytes(width, "big")
        for io_id, value in group.items():
            out += io_id.to_bytes(width, "big") + value.to_bytes(size, "big")
    if extended:
        out += struct.pack(">H", len(nx))
        for io_id, blob in nx.items():
            out += struct.pack(">HH", io_id, len(blob)) + blob
    return out


def encode_avl_packet(records: list[AvlRecord], codec: int = CODEC_8E) -> bytes:
    body = b"".join(encode_record(r, codec == CODEC_8E) for r in records)
    return frame_packet(bytes([codec, len(records)]) + body + bytes([len(records)]))
