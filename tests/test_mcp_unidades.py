"""Piezas del servidor MCP que no necesitan la API: formato y mensajes de error."""

import re
from datetime import UTC, datetime

import httpx
import pytest

from source.mcp.errores import ErrorApi, leer_json
from source.mcp.formato import (
    ErrorFecha,
    hora_local,
    km,
    leer_fecha,
    limpiar_texto,
    minutos,
    normalizar_patente,
    periodo,
)


def test_fechas():
    assert leer_fecha("2026-12-05").isoformat() == "2026-12-05T00:00:00-03:00"
    assert leer_fecha("2026-12-05", fin=True).isoformat() == "2026-12-05T23:59:59.999999-03:00"
    assert leer_fecha("2026-12-05T14:30").isoformat() == "2026-12-05T14:30:00-03:00"
    assert leer_fecha("2026-12-05T14:30Z").isoformat() == "2026-12-05T14:30:00+00:00"
    assert hora_local("2026-12-05T14:30:00") == "2026-12-05T11:30:00-03:00"
    ahora = datetime(2026, 12, 5, 12, tzinfo=UTC)
    inicio, fin = periodo(None, None, ahora)
    assert (fin - inicio).total_seconds() == 86400 and fin == ahora
    with pytest.raises(ErrorFecha):
        leer_fecha("05/12/2026")


def test_unidades_y_textos():
    assert (km(1234.5), minutos(90)) == (1.23, 1.5)
    assert limpiar_texto("  San\u202e Mar\u200btín\n\t 100\x07 ") == "San Martín 100"
    assert limpiar_texto("a" * 500) == "a" * 200
    assert limpiar_texto(None) is None
    assert limpiar_texto("\u3164\u2800\u200b") == ""
    assert limpiar_texto("uno dos", 4) == "uno"
    assert normalizar_patente(" ab-123 cd ") == "AB123CD"


@pytest.mark.parametrize(
    ("respuesta", "mensaje"),
    [
        (httpx.Response(302, headers={"Location": "https://otro.example.com"}), r"\(302\)"),
        (httpx.Response(401), "volvé a conectar"),
        (httpx.Response(403), "denegó el acceso"),
        (httpx.Response(404), "404"),
        (httpx.Response(422, json={"detail": "El rango no puede superar 31 días"}), "31 días"),
        (httpx.Response(422, json={"detail": [{"input": "dato-enviado"}]}), r"\(422\)\.$"),
        (httpx.Response(429, headers={"Retry-After": "30"}), "en 30 segundos"),
        (httpx.Response(500, text="Traceback"), "error interno"),
        (httpx.Response(200, text="<html>"), "no es JSON"),
    ],
)
def test_errores_de_la_api(respuesta, mensaje):
    with pytest.raises(ErrorApi) as info:
        leer_json(respuesta)
    assert re.search(mensaje, str(info.value))
    assert "Traceback" not in str(info.value)
