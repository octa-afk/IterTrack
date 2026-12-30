"""Reglas de la pantalla de geocercas (`frontend/src/lib/geocercas.ts`), ejecutadas en Node."""

from pathlib import Path

import pytest

from source.models.geofence import MAX_GEOFENCE_RADIUS_M, MIN_GEOFENCE_RADIUS_M
from tests.test_mcp_frontend import correr_en_node

MODULO = (
    Path(__file__).resolve().parent.parent / "frontend" / "src" / "lib" / "geocercas.ts"
)


def test_los_topes_del_radio_son_los_del_servidor():
    topes = correr_en_node(MODULO, "[m.RADIO_MIN, m.RADIO_MAX]", None)
    assert topes == [MIN_GEOFENCE_RADIUS_M, MAX_GEOFENCE_RADIUS_M]


def test_el_control_llega_a_los_dos_extremos_y_siempre_avanza():
    radios = correr_en_node(
        MODULO, "Array.from({ length: 101 }, (_, i) => m.radioDePaso(i * 10))", None
    )
    assert isinstance(radios, list)
    assert (radios[0], radios[-1]) == (MIN_GEOFENCE_RADIUS_M, MAX_GEOFENCE_RADIUS_M)
    assert radios == sorted(set(radios))


@pytest.mark.parametrize(("metros", "esperado"), [(0, 150), (99_999, 5000), (387, 387)])
def test_el_radio_escrito_se_acota(metros, esperado):
    assert correr_en_node(MODULO, "m.acotarRadio(arg)", metros) == esperado


@pytest.mark.parametrize(
    ("sale", "entra", "desde", "hasta", "texto"),
    [
        (True, False, "22:00:00", "06:00:00", "Alerta si sale, de 22:00 a 06:00"),
        (True, True, None, None, "Alerta si entra o sale, todo el día"),
        (False, True, None, None, "Alerta si entra, todo el día"),
        (False, False, "22:00:00", "06:00:00", "Sin alertas, sólo guarda movimientos"),
    ],
)
def test_resumen_de_una_zona(sale, entra, desde, hasta, texto):
    zona = {
        "alert_on_exit": sale,
        "alert_on_enter": entra,
        "alert_from": desde,
        "alert_to": hasta,
    }
    assert correr_en_node(MODULO, "m.resumenAlertas(arg)", zona) == texto


@pytest.mark.parametrize(("minutos", "tarde"), [("02:10:11", False), ("02:50:00", True)])
def test_se_dice_que_llego_tarde_solo_si_falto_senal(minutos, tarde):
    evento = {
        "occurred_at": "2026-12-29T02:10:00Z",
        "detected_at": f"2026-12-29T{minutos}Z",
    }
    assert correr_en_node(MODULO, "m.llegoTarde(arg)", evento) is tarde
