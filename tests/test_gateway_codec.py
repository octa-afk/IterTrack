"""Tests del decodificador Teltonika (Codec 8 / 8E): puro, sin red ni base."""

import struct
from datetime import UTC, datetime

import pytest

from source.gateway.codec import (
    CODEC_8,
    CODEC_8E,
    AvlPacket,
    AvlRecord,
    CodecError,
    ImeiGreeting,
    Incomplete,
    build_ack,
    crc16_ibm,
    parse_avl_packet,
    parse_imei,
    record_batch_id,
    record_sequence,
    record_to_ingest_point,
)
from source.schemas.ingestion import DeviceIngestPoint

# --- Tramas de ejemplo ------------------------------------------------------
# Wiki de Teltonika, «Codec 8» (los CRC se verifican en test_crc_de_las_tramas).
WIKI_C8_UNO = (
    "000000000000003608010000016B40D8EA30010000000000000000000000000000000105021503"
    "010101425E0F01F10000601A014E0000000000000000010000C7CF"
)
WIKI_C8_OTRO = (
    "000000000000002808010000016B40D9AD80010000000000000000000000000000000103021503"
    "010101425E100000010000F22A"
)
WIKI_C8_DOS = (
    "000000000000004308020000016B40D57B480100000000000000000000000000000001010101"
    "000000000000016B40D5C198010000000000000000000000000000000101010101000000020000252C"
)
# Repositorio de Traccar (TeltonikaProtocolDecoderTest), Apache 2.0.
TRACCAR_C8_VELOCIDAD = (
    "000000000000004c08010000016818d500580009c28d9f1cb3757a00be00c60f0053000f06f001"
    "1503c80001011d00fc0007423799180053cdf80dce426f430f88190bb8560bb802f100005aa110"
    "002887e000010000ee8d"
)
TRACCAR_C8E_NX = (
    "000000000000004b8e010000018368952793000f0e54fc209ab05800b300b40e00002a4f000100"
    "0000000000000000012a4f001e011c0001a40110eb47706aa38255aa96f21a154e2d00550d0100"
    "0e020bd6010000823f"
)
TRACCAR_C8E_TRECE = (
    "00000000000004b28e0d000001a18d83af6b0110d52ca2f0a3260b058300180e00000181000100"
    "000000000000000001018100511101000000000000000000007cd9f412e2cda421e2c56db5dffb"
    "48d2b060d0f5a71096e0000000009a27e2c56db5dffb48d2b060d0f5a71096e00c48001e9b0100"
    "112233445566778899abcde6fb005898000001a18d83c6db0110d52ca2f0a3260b058100180e00"
    "000181000100000000000000000001018100671101000000000000000000007cd9f412e2cda527"
    "e2c56db5dffb48d2b060d0f5a71096e00c30001e9a27e2c56db5dffb48d2b060d0f5a71096e00c"
    "48001e9b0100112233445566778899abcde6fb00589821e2c56db5dffb48d2b060d0f5a71096e0"
    "000000009d000001a18d8495e30110d52ca2f0a3260b056b00180e000001810001000000000000"
    "00000001018100551101000000000000000000007cd9f412e2cdae21e2c56db5dffb48d2b060d0"
    "f5a71096e0000000009921e2c56db5dffb48d2b060d0f5a71096e0000000009921e2c56db5dffb"
    "48d2b060d0f5a71096e0000000009e000001a18d84b5230110d52ca2f0a3260b057500180d0000"
    "01810001000000000000000000010181003f1101000000000000000000007cd9f412e2cda721e2"
    "c56db5dffb48d2b060d0f5a71096e0000000009921e2c56db5dffb48d2b060d0f5a71096e00000"
    "000099000001a18d84b90b0110d52ca2f0a3260b057500180e0000018100010000000000000000"
    "0001018100291101000000000000000000007cd9f412e2cda721e2c56db5dffb48d2b060d0f5a7"
    "1096e00000000099000001a18d84e7eb0110d52ca2f0a3260b057700180e000001810001000000"
    "00000000000001018100131101000000000000000000007cd9f412e2cda8000001a18d84ff5b01"
    "10d52ca2f0a3260b057400180e0000018100010000000000000000000101810029110100000000"
    "0000000000007cd9f412e2cda721340600dd353540769f8925d62271ad95d1445026b8000001a1"
    "8d850b130110d52ca2f0a3260b057600180e000001810001000000000000000000010181003f11"
    "01000000000000000000007cd9f412e2cdae21340600dd353540769f8925d62271ad95d1445026"
    "b62137e3c199e7444f8eaafc9d12e0398c92d1445026ad000001a18d85e9bb0110d52ca2f0a326"
    "0b057500180e00000181000100000000000000000001018100291101000000000000000000007c"
    "d9f412e2cda82137e3c199e7444f8eaafc9d12e0398c92d1445026ad000001a18d85f18b0110d5"
    "2ca2f0a3260b057500180e00000181000100000000000000000001018100131101000000000000"
    "000000007cd9f412e2cdae000001a18d8691b30110d52ca2f0a3260b057700180e000001810001"
    "00000000000000000001018100291101000000000000000000007cd9f412e2cdae214507b0f859"
    "8c48ecaa4006cf14d7db6c9f3852b39a000001a18d87b2c30110d52ed8f0a328d7056d00ba0e00"
    "000181000100000000000000000001018100131101000000000000000000007cd9f412e2cda900"
    "0001a18d87e1a30110d52ee9f0a32a46056a00130e000001810001000000000000000000010181"
    "00251101000000000000000000007cd9f412e2cdad0125047074868d55aad0ae1a1f31380055a2"
    "0d0000ab0b"
)

# Los tres de la wiki traen lat/lng 0 y 0 satélites: sin fix.
FRAMES_SIN_FIX = [WIKI_C8_UNO, WIKI_C8_OTRO, WIKI_C8_DOS]
# Tramas de Traccar con registros reales.
FRAMES_CON_FIX = [TRACCAR_C8_VELOCIDAD, TRACCAR_C8E_NX, TRACCAR_C8E_TRECE]


def _hex(value: str) -> bytes:
    return bytes.fromhex(value)


def _packet(buf: bytes) -> AvlPacket:
    result = parse_avl_packet(buf)
    assert isinstance(result, AvlPacket)
    return result


# --- Encoder mínimo para las pruebas ---------------------------------------


def _frame(data: bytes) -> bytes:
    return b"\x00\x00\x00\x00" + struct.pack(">I", len(data)) + data + struct.pack(
        ">I", crc16_ibm(data)
    )


def _encode_record(rec: AvlRecord, extended: bool) -> bytes:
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


def _size_of(value: int) -> int:
    for size in (1, 2, 4, 8):
        if value < 1 << (size * 8):
            return size
    raise ValueError(value)


def _encode(records: list[AvlRecord], codec: int = CODEC_8E) -> bytes:
    body = b"".join(_encode_record(r, codec == CODEC_8E) for r in records)
    return _frame(bytes([codec, len(records)]) + body + bytes([len(records)]))


def _record(**over: object) -> AvlRecord:
    base: dict[str, object] = {
        "timestamp_ms": 1_700_000_000_123,
        "priority": 1,
        "longitude": -64.1888125,
        "latitude": -31.4200833,
        "altitude": -12,
        "heading": 270,
        "satellites": 9,
        "speed_kmh": 47,
        "event_io_id": 0,
        "io": {1: 1, 239: 1, 66: 12345, 16: 70000, 17: 2**40},
    }
    base.update(over)
    return AvlRecord(**base)  # type: ignore[arg-type]


# --- CRC --------------------------------------------------------------------


def test_crc16_ibm_valor_de_referencia() -> None:
    assert crc16_ibm(b"123456789") == 0xBB3D
    assert crc16_ibm(b"") == 0


@pytest.mark.parametrize("frame", FRAMES_SIN_FIX + FRAMES_CON_FIX)
def test_crc_de_las_tramas(frame: str) -> None:
    raw = _hex(frame)
    (length,) = struct.unpack_from(">I", raw, 4)
    assert len(raw) == 12 + length
    (crc,) = struct.unpack_from(">I", raw, 8 + length)
    assert crc16_ibm(raw[8 : 8 + length]) == crc


# --- Saludo -----------------------------------------------------------------


def test_parse_imei_traccar() -> None:
    result = parse_imei(_hex("000F313233343536373839303132333435"))
    assert result == ImeiGreeting(imei="123456789012345", consumed=17)


def test_parse_imei_con_bytes_de_mas_reporta_lo_consumido() -> None:
    result = parse_imei(b"\x00\x0f123456789012345" + b"\x00\x00")
    assert isinstance(result, ImeiGreeting)
    assert result.consumed == 17


def test_parse_imei_parcial_pide_lo_que_falta() -> None:
    full = b"\x00\x0f123456789012345"
    assert parse_imei(b"") == Incomplete(2)
    assert parse_imei(full[:1]) == Incomplete(1)
    assert parse_imei(full[:2]) == Incomplete(15)
    assert parse_imei(full[:10]) == Incomplete(7)


@pytest.mark.parametrize(
    "buf",
    [
        b"\x00\x0e12345678901234",  # largo 14
        b"\x00\x10" + b"1" * 16,  # largo 16
        b"\x00\x0f12345678901234x",  # no numérico
        b"\x00\x0f12345678901234\xc3",  # no ASCII
        b"\x00\x00",
    ],
)
def test_parse_imei_invalido(buf: bytes) -> None:
    with pytest.raises(CodecError):
        parse_imei(buf)


def test_build_ack() -> None:
    assert build_ack(0) == b"\x00\x00\x00\x00"
    assert build_ack(13) == b"\x00\x00\x00\x0d"


# --- Tramas de la wiki (Codec 8) --------------------------------------------


def test_wiki_codec8_un_registro() -> None:
    packet = _packet(_hex(WIKI_C8_UNO))
    assert packet.codec_id == CODEC_8
    assert packet.consumed == 66
    (rec,) = packet.records
    assert rec.timestamp_ms == 1560161086000
    assert rec.recorded_at == datetime(2019, 6, 10, 10, 4, 46, tzinfo=UTC)
    assert rec.priority == 1
    assert (rec.longitude, rec.latitude, rec.satellites) == (0.0, 0.0, 0)
    assert rec.event_io_id == 1
    assert rec.io == {21: 3, 1: 1, 66: 24079, 241: 24602, 78: 0}
    assert not rec.has_fix


def test_wiki_codec8_otro_registro() -> None:
    (rec,) = _packet(_hex(WIKI_C8_OTRO)).records
    assert rec.timestamp_ms == 1560161136000
    assert rec.io == {21: 3, 1: 1, 66: 24080}


def test_wiki_codec8_dos_registros() -> None:
    packet = _packet(_hex(WIKI_C8_DOS))
    assert [r.timestamp_ms for r in packet.records] == [1560160861000, 1560160879000]
    assert [r.io for r in packet.records] == [{1: 0}, {1: 1}]


# --- Tramas de Traccar ------------------------------------------------------


def test_traccar_codec8_con_posicion_y_velocidad() -> None:
    (rec,) = _packet(_hex(TRACCAR_C8_VELOCIDAD)).records
    assert rec.timestamp_ms == 1546604839000
    assert rec.latitude == pytest.approx(48.1523066)
    assert rec.longitude == pytest.approx(16.3745183)
    assert (rec.altitude, rec.heading, rec.satellites, rec.speed_kmh) == (190, 198, 15, 83)
    assert len(rec.io) == 15
    assert rec.io[16] == 2656224 and rec.io[67] == 3976
    assert rec.has_fix


def test_traccar_codec8e_con_grupo_nx() -> None:
    packet = _packet(_hex(TRACCAR_C8E_NX))
    assert packet.codec_id == CODEC_8E
    (rec,) = packet.records
    assert rec.timestamp_ms == 1663906949011
    assert rec.latitude == pytest.approx(54.70086)
    assert rec.longitude == pytest.approx(25.25975)
    assert (rec.altitude, rec.heading, rec.satellites, rec.speed_kmh) == (179, 180, 14, 0)
    assert rec.priority == 0
    assert rec.event_io_id == 10831
    nx = rec.io[10831]
    assert isinstance(nx, bytes) and len(nx) == 30 and nx.startswith(b"\x01\x1c\x00\x01")


def test_traccar_codec8e_trece_registros_hemisferio_sur() -> None:
    packet = _packet(_hex(TRACCAR_C8E_TRECE))
    assert len(packet.records) == 13
    assert packet.consumed == 1214
    first = packet.records[0]
    assert first.latitude == pytest.approx(-25.7743349)  # int32 con signo
    assert first.longitude == pytest.approx(28.240605)
    assert first.altitude == 1411 and first.heading == 24 and first.satellites == 14
    assert first.event_io_id == 385
    assert all(r.has_fix for r in packet.records)


# --- Buffers parciales y concatenados ---------------------------------------


@pytest.mark.parametrize("frame", FRAMES_SIN_FIX + FRAMES_CON_FIX)
def test_cualquier_prefijo_es_incompleto_sin_lanzar(frame: str) -> None:
    raw = _hex(frame)
    for cut in range(len(raw)):
        result = parse_avl_packet(raw[:cut])
        assert isinstance(result, Incomplete)
        assert result.needed >= 1
        # Con lo que faltaba como mínimo, la cuenta cierra o vuelve a pedir.
        if cut >= 8:
            assert result.needed == len(raw) - cut


def test_buffer_vacio_pide_el_encabezado() -> None:
    assert parse_avl_packet(b"") == Incomplete(8)


def test_dos_paquetes_en_el_mismo_buffer() -> None:
    a, b = _hex(WIKI_C8_UNO), _hex(WIKI_C8_DOS)
    first = _packet(a + b)
    assert first.consumed == len(a)
    second = _packet((a + b)[first.consumed :])
    assert len(second.records) == 2


# --- Errores ----------------------------------------------------------------


def test_preambulo_distinto_de_cero() -> None:
    raw = bytearray(_hex(WIKI_C8_UNO))
    raw[3] = 1
    with pytest.raises(CodecError, match="preámbulo"):
        parse_avl_packet(bytes(raw))
    with pytest.raises(CodecError, match="preámbulo"):
        parse_avl_packet(b"\x00\x01")  # se detecta sin esperar más bytes


@pytest.mark.parametrize("length", [0, 2, 64 * 1024 + 1, 0xFFFFFFFF])
def test_largo_fuera_de_rango(length: int) -> None:
    buf = b"\x00\x00\x00\x00" + struct.pack(">I", length)
    with pytest.raises(CodecError, match="fuera de rango"):
        parse_avl_packet(buf)


def test_largo_maximo_configurable() -> None:
    with pytest.raises(CodecError, match="fuera de rango"):
        parse_avl_packet(_hex(WIKI_C8_UNO), max_data_length=10)


def test_crc_invalido() -> None:
    raw = bytearray(_hex(WIKI_C8_UNO))
    raw[-1] ^= 0xFF
    with pytest.raises(CodecError, match="CRC"):
        parse_avl_packet(bytes(raw))
    raw = bytearray(_hex(WIKI_C8_UNO))
    raw[20] ^= 0x01  # un dato corrupto con el CRC original
    with pytest.raises(CodecError, match="CRC"):
        parse_avl_packet(bytes(raw))


@pytest.mark.parametrize("codec", [0x07, 0x0C, 0x10, 0x00])
def test_codec_desconocido(codec: int) -> None:
    with pytest.raises(CodecError, match="codec desconocido"):
        parse_avl_packet(_frame(bytes([codec, 0, 0])))


def test_n_inicial_distinto_del_final() -> None:
    body = _encode_record(_record(), extended=True)
    frame = _frame(bytes([CODEC_8E, 1]) + body + bytes([2]))
    with pytest.raises(CodecError, match="N inicial"):
        parse_avl_packet(frame)


def test_registro_truncado_con_crc_valido() -> None:
    body = _encode_record(_record(), extended=True)
    frame = _frame(bytes([CODEC_8E, 1]) + body[:-3] + bytes([1]))
    with pytest.raises(CodecError, match="truncado"):
        parse_avl_packet(frame)


def test_bytes_sobrantes_tras_los_registros() -> None:
    body = _encode_record(_record(), extended=True)
    frame = _frame(bytes([CODEC_8E, 1]) + body + b"\xaa\xbb" + bytes([1]))
    with pytest.raises(CodecError, match="sobrantes"):
        parse_avl_packet(frame)


def test_n_mayor_que_los_registros_presentes() -> None:
    body = _encode_record(_record(), extended=True)
    frame = _frame(bytes([CODEC_8E, 2]) + body + bytes([2]))
    with pytest.raises(CodecError, match="truncado"):
        parse_avl_packet(frame)


def test_paquete_sin_registros() -> None:
    packet = _packet(_frame(bytes([CODEC_8E, 0, 0])))
    assert packet.records == []


# --- Fix y conversión a punto de ingesta -------------------------------------


@pytest.mark.parametrize(
    ("over", "expected"),
    [
        ({}, True),
        ({"satellites": 0}, False),
        ({"latitude": 0.0, "longitude": 0.0}, False),
        ({"latitude": 0.0}, True),  # sobre el ecuador, no es «0,0»
    ],
)
def test_has_fix(over: dict[str, object], expected: bool) -> None:
    assert _record(**over).has_fix is expected


def test_registro_a_punto_de_ingesta() -> None:
    rec = _record(timestamp_ms=1_700_000_000_123)  # 2023-11-14 22:13:20.123 UTC
    assert record_batch_id(rec) == "tlt:2023-11-14"
    assert record_sequence(rec) == (22 * 3600 + 13 * 60 + 20) * 1000 + 123
    point = record_to_ingest_point(rec)
    assert set(point) == {"sequence", "lat", "long", "speed", "heading", "recorded_at"}
    assert point["recorded_at"] == datetime(2023, 11, 14, 22, 13, 20, 123000, tzinfo=UTC)
    validated = DeviceIngestPoint(**point)
    assert validated.lat == pytest.approx(-31.4200833)
    assert validated.long == pytest.approx(-64.1888125)
    assert validated.speed == 47 and validated.heading == 270
    assert validated.sequence == point["sequence"]


def test_clave_de_deduplicacion_estable_y_acotada() -> None:
    a = _record(timestamp_ms=1_700_000_000_123)
    b = _record(timestamp_ms=1_700_000_000_123, speed_kmh=99)
    assert (record_batch_id(a), record_sequence(a)) == (record_batch_id(b), record_sequence(b))
    midnight = _record(timestamp_ms=1_700_006_400_000)  # 2023-11-15 00:00:00 UTC
    assert record_sequence(midnight) == 0 and record_batch_id(midnight) == "tlt:2023-11-15"
    last = _record(timestamp_ms=1_700_006_399_999)
    assert record_sequence(last) == 86_399_999 and record_batch_id(last) == "tlt:2023-11-14"


def test_tramas_de_traccar_producen_puntos_validos() -> None:
    for frame in (TRACCAR_C8_VELOCIDAD, TRACCAR_C8E_NX, TRACCAR_C8E_TRECE):
        for rec in _packet(_hex(frame)).records:
            DeviceIngestPoint(**record_to_ingest_point(rec))


# --- Ida y vuelta -----------------------------------------------------------


@pytest.mark.parametrize("codec", [CODEC_8, CODEC_8E])
def test_ida_y_vuelta(codec: int) -> None:
    records = [
        _record(),
        _record(
            timestamp_ms=1_700_000_001_000,
            longitude=179.9999999,
            latitude=-89.9999999,
            altitude=32767,
            heading=359,
            satellites=0,
            speed_kmh=65535,
            event_io_id=239,
            io={},
        ),
    ]
    if codec == CODEC_8E:
        records[0] = _record(io={1: 1, 66: 12345, 16: 70000, 17: 2**40, 385: b"\x01\x02\x03", 386: b""})
    else:
        records[0] = _record(io={1: 1, 66: 12345, 16: 70000, 17: 2**40})
    packet = _packet(_encode(records, codec))
    assert packet.codec_id == codec
    assert packet.records == records


def test_ida_y_vuelta_con_ids_de_dos_bytes_solo_en_8e() -> None:
    rec = _record(io={300: 7, 4000: 2**20})
    assert _packet(_encode([rec], CODEC_8E)).records == [rec]


@pytest.mark.parametrize("timestamp_ms", [253_402_300_800_000, 2**63, 2**64 - 1])
def test_timestamp_fuera_de_rango_es_error_de_dominio(timestamp_ms):
    # Con CRC válido, un timestamp que datetime no representa debe cortarse en
    # el parser con CodecError, no explotar después en recorded_at.
    frame = _encode([_record(timestamp_ms=timestamp_ms)])
    with pytest.raises(CodecError, match="timestamp"):
        parse_avl_packet(frame)


def test_timestamp_maximo_representable_se_acepta():
    frame = _encode([_record(timestamp_ms=253_402_300_799_999)])
    packet = parse_avl_packet(frame)
    assert isinstance(packet, AvlPacket)
    assert packet.records[0].recorded_at.year == 9999
