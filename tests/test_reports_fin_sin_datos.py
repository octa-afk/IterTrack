"""Recorridos que terminan porque el equipo dejó de reportar (`ended_no_data` en `/reports/drives`).

El reloj de los reportes queda fijo en `AHORA`: los bordes son exactos.
"""

import csv
import io
from datetime import timedelta

import pytest

from source.models.organization import Organization
from source.models.truck import TrackingPoint, Truck
from tests.test_reports_en_curso import AHORA, _get, _poner_reloj, _reportar, _segundo

MIN = 60
DETENIDO = 0.0
ANDANDO = 40.0
CAMPOS = {
    "truck_id", "plate", "start_at", "end_at", "duration_s", "distance_m", "avg_speed_kmh",
    "max_speed_kmh", "start_lat", "start_long", "end_lat", "end_long", "ended_no_data",
}  # fmt: skip


@pytest.fixture(autouse=True)
def reloj(monkeypatch):
    _poner_reloj(monkeypatch)


@pytest.fixture(autouse=True)
def camion(db_session, test_org, test_truck):
    test_org.stale_after_min = 10
    db_session.commit()
    return test_truck


def _andar(db, ultimo, *, puntos=6, cada=30, camion_id=1):
    """Un recorrido de `puntos` puntos, a ~111 m uno del otro, que termina en `ultimo`."""
    for i in range(puntos):
        db.add(
            TrackingPoint(
                truck_id=camion_id, lat=-31.5 + 0.001 * i, long=-64.18, speed=ANDANDO, heading=90,
                recorded_at=AHORA + timedelta(seconds=ultimo - cada * (puntos - 1 - i)),
            )
        )  # fmt: skip
    db.commit()


def _fines(client, **params):
    """`(segundo en que termina, ended_no_data)` de cada recorrido, del más viejo al más nuevo."""
    filas = _get(client, "drives", **params).json()
    assert all(type(f["ended_no_data"]) is bool for f in filas)
    return [(_segundo(f["end_at"]), f["ended_no_data"]) for f in reversed(filas)]


BORDES = pytest.mark.parametrize(
    ("umbral_min", "hueco", "esperado"),
    [
        pytest.param(10, 30, False, id="sin-hueco"),
        pytest.param(10, 10 * MIN - 1, False, id="un-segundo-menos"),
        pytest.param(10, 10 * MIN, False, id="justo-en-el-umbral"),
        pytest.param(10, 10 * MIN + 0.5, True, id="medio-segundo-mas"),
        pytest.param(10, 10 * MIN + 1, True, id="un-segundo-mas"),
        pytest.param(10, 90 * MIN, True, id="mucho-mas"),
        pytest.param(2, 2 * MIN, False, id="umbral-corto-justo"),
        pytest.param(2, 2 * MIN + 1, True, id="umbral-corto-un-segundo-mas"),
        pytest.param(30, 30 * MIN, False, id="umbral-largo-justo"),
        pytest.param(30, 30 * MIN + 1, True, id="umbral-largo-un-segundo-mas"),
    ],
)


# --- el hueco, hasta cada uno de sus finales posibles ------------------------


@BORDES
def test_hasta_ahora_si_no_hay_mas_puntos(
    admin_client, db_session, test_org, umbral_min, hueco, esperado
):
    """El período sigue en el futuro: el hueco se mide hasta ahora, no hasta el fin pedido."""
    test_org.stale_after_min = umbral_min
    _andar(db_session, -hueco)
    assert _fines(admin_client, hasta=3 * 3600) == [(-hueco, esperado)]


@BORDES
def test_hasta_el_fin_del_periodo_si_ya_paso(
    admin_client, db_session, test_org, umbral_min, hueco, esperado
):
    """Un período de hace una hora: lo que siguió callado después no cuenta."""
    test_org.stale_after_min = umbral_min
    _andar(db_session, -3600 - hueco)
    assert _fines(admin_client, hasta=-3600) == [(-3600 - hueco, esperado)]


@BORDES
def test_hasta_el_punto_siguiente(
    admin_client, db_session, test_org, umbral_min, hueco, esperado
):
    """Un solo punto después alcanza, aunque no llegue a ser una detención.

    Es el último: el silencio que le sigue, de una hora, no es del recorrido.
    """
    test_org.stale_after_min = umbral_min
    _andar(db_session, -3600 - hueco)
    _reportar(db_session, DETENIDO, -3600)
    assert _fines(admin_client) == [(-3600 - hueco, esperado)]


def test_un_punto_andando_dentro_del_umbral_es_parte_del_recorrido(admin_client, db_session):
    """Diez minutos justos no cortan: el recorrido llega hasta ese punto."""
    _andar(db_session, -10 * MIN)
    _reportar(db_session, ANDANDO, 0)
    assert _fines(admin_client) == [(0, False)]


def test_un_punto_andando_despues_del_corte(admin_client, db_session):
    _andar(db_session, -10 * MIN - 1)
    _reportar(db_session, ANDANDO, 0)
    assert _fines(admin_client) == [(-601, True)]


def test_por_defecto_el_periodo_llega_hasta_ahora(admin_client, db_session):
    _andar(db_session, -10 * MIN - 1)
    respuesta = admin_client.get("/reports/drives")
    assert respuesta.status_code == 200, respuesta.text
    assert [f["ended_no_data"] for f in respuesta.json()] == [True]


def test_un_punto_posterior_al_periodo_no_cuenta(admin_client, db_session):
    """El siguiente llega un segundo después del fin: vale el hueco hasta el fin."""
    _andar(db_session, -3600 - 11 * MIN)
    _reportar(db_session, DETENIDO, -3600 + 1)
    assert _fines(admin_client, hasta=-3600) == [(-3600 - 11 * MIN, True)]


def test_un_periodo_que_corta_el_recorrido_no_es_falta_de_datos(admin_client, db_session):
    _andar(db_session, -3000, puntos=41)
    assert _fines(admin_client, hasta=-3600) == [(-3600, False)]


def test_un_ultimo_punto_adelantado_no_es_falta_de_datos(admin_client, db_session):
    _andar(db_session, 30)
    assert _fines(admin_client, hasta=3600) == [(30, False)]


# --- qué viene después del recorrido -----------------------------------------


def test_una_detencion_dentro_del_umbral_y_despues_silencio(admin_client, db_session):
    """El camión paró y recién después se calló: el recorrido terminó con datos."""
    _andar(db_session, -5000)
    _reportar(db_session, DETENIDO, *range(-4970, -4700, 30))
    assert _fines(admin_client) == [(-5000, False)]


def test_una_detencion_corta_dentro_del_umbral_tambien(admin_client, db_session):
    """Menos de 2 minutos no figura como detención, pero son puntos."""
    _andar(db_session, -5000)
    _reportar(db_session, DETENIDO, -4970, -4940)
    assert _get(admin_client, "stops").json() == []
    assert _fines(admin_client) == [(-5000, False)]


def test_una_detencion_despues_del_corte(admin_client, db_session):
    _andar(db_session, -5000)
    _reportar(db_session, DETENIDO, *range(-5000 + 601, -4000, 30))
    assert len(_get(admin_client, "stops").json()) == 1
    assert _fines(admin_client) == [(-5000, True)]


def test_un_corte_entre_dos_recorridos(admin_client, db_session):
    _andar(db_session, -5000)
    _andar(db_session, -60)
    assert _fines(admin_client) == [(-5000, True), (-60, False)]


def test_dos_recorridos_separados_por_una_detencion(admin_client, db_session):
    _andar(db_session, -2000)
    _reportar(db_session, DETENIDO, *range(-1970, -1700, 30))
    _andar(db_session, -1500)
    assert _fines(admin_client) == [(-2000, False), (-1500, True)]


def test_un_semaforo_no_corta_ni_cuenta_como_el_final(admin_client, db_session):
    """El alto corto se absorbe: vale el último punto del recorrido entero."""
    _andar(db_session, -1000)
    _reportar(db_session, DETENIDO, -970, -940)
    _andar(db_session, -700, puntos=8)
    assert _fines(admin_client) == [(-700, True)]


def test_un_recorrido_dentro_del_umbral_que_no_cuenta(admin_client, db_session):
    """Arranca de nuevo pero sin moverse 100 m: no es recorrido, sí hay datos."""
    _andar(db_session, -5000)
    _reportar(db_session, DETENIDO, *range(-4970, -4700, 30))
    _reportar(db_session, ANDANDO, -4690, -4680)
    assert _fines(admin_client) == [(-5000, False)]


# --- de qué camión y de qué organización --------------------------------------


def test_los_puntos_de_otro_camion_no_cuentan(admin_client, db_session, test_org):
    db_session.add(Truck(id=2, plate="AAA111", organization_id=test_org.id))
    db_session.commit()
    _andar(db_session, -5000)
    _reportar(db_session, DETENIDO, *range(-4990, 0, 30), camion_id=2)
    assert _fines(admin_client) == [(-5000, True)]


def test_platform_admin_usa_el_umbral_de_la_duenia(platform_client, db_session, test_org2):
    """Mismos puntos en los tres: vale el umbral de cada dueña y no el de quien mira."""
    tercera = Organization(name="Test Org 3", invitation_code="TEST-CODE-3", stale_after_min=5)
    db_session.add(tercera)
    test_org2.stale_after_min = 30
    db_session.commit()
    db_session.add_all(
        [
            Truck(id=2, plate="BBB222", organization_id=test_org2.id),
            Truck(id=3, plate="CCC333", organization_id=tercera.id),
        ]
    )
    db_session.commit()
    for camion_id in (1, 2, 3):
        _andar(db_session, -8 * MIN, camion_id=camion_id)

    filas = _get(platform_client, "drives").json()
    assert {f["plate"]: f["ended_no_data"] for f in filas} == {
        "TEST123": False,
        "BBB222": False,
        "CCC333": True,
    }


def test_el_ahora_es_uno_solo_para_todos_los_camiones(
    admin_client, db_session, test_org, monkeypatch
):
    """Con un reloj que avanza 10 s por lectura, tomarlo por camión daría filas distintas.

    Faltan 30 s para el umbral: una lectura (y hasta tres más en otra parte del pedido)
    da siempre false; una por cada uno de los ocho camiones, no.
    """
    db_session.add_all(
        [Truck(id=i, plate=f"AAA11{i}", organization_id=test_org.id) for i in range(2, 9)]
    )
    db_session.commit()
    for camion_id in range(1, 9):
        _andar(db_session, -10 * MIN + 30, camion_id=camion_id)
    _poner_reloj(monkeypatch, paso=timedelta(seconds=10))
    assert _fines(admin_client, hasta=3600) == [(-570, False)] * 8


# --- lo demás no cambia --------------------------------------------------------


def test_la_fila_solo_suma_el_campo(admin_client, db_session):
    _andar(db_session, -5000)
    (fila,) = _get(admin_client, "drives").json()
    assert set(fila) == CAMPOS
    assert fila["ended_no_data"] is True
    # El fin y la duración siguen llegando hasta el último punto.
    assert (_segundo(fila["start_at"]), _segundo(fila["end_at"])) == (-5150, -5000)
    assert fila["duration_s"] == 150


def test_los_otros_reportes_no_lo_informan(admin_client, db_session):
    _andar(db_session, -5000)
    _reportar(db_session, DETENIDO, *range(-4970, -4700, 30))
    _reportar(db_session, 120.0, -4690, -4675, -4660)
    for path in ("stops", "speeding", "summary"):
        (fila,) = _get(admin_client, path).json()
        assert "ended_no_data" not in fila, path


def test_el_csv_no_cambia(admin_client, db_session):
    _andar(db_session, -5000)
    texto = _get(admin_client, "drives", format="csv").content.decode("utf-8-sig")
    assert list(csv.reader(io.StringIO(texto), delimiter=";")) == [
        [
            "Patente", "Inicio (hora de Córdoba)", "Fin (hora de Córdoba)", "Duración (h:mm:ss)",
            "Distancia (km)", "Velocidad media (km/h)", "Velocidad máxima (km/h)",
            "Latitud inicial", "Longitud inicial", "Latitud final", "Longitud final",
        ],
        [
            "TEST123", "05/03/2026 10:34:10", "05/03/2026 10:36:40", "0:02:30",
            "0,56", "13,3", "40,0", "-31,500000", "-64,180000", "-31,495000", "-64,180000",
        ],
    ]  # fmt: skip
