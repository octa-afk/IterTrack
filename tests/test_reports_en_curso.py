"""Detenciones y excesos en curso (`ongoing` en `/reports/stops` y `/reports/speeding`)."""

import csv
import io
from datetime import UTC, datetime, timedelta

import pytest

import source.services.reports as reports
from source.models.organization import Organization
from source.models.truck import TrackingPoint, Truck

# El reloj de los reportes queda fijo en este instante: los bordes son exactos.
AHORA = datetime(2026, 3, 5, 15, 0, tzinfo=UTC)
MIN = 60
DETENIDO = 0.0
LENTO = 60.0
RAPIDO = 100.0
VELOCIDAD = {"stops": DETENIDO, "speeding": RAPIDO}
AMBOS = pytest.mark.parametrize("path", ["stops", "speeding"])
CAMPOS_DETENCION = {
    "truck_id", "plate", "start_at", "end_at", "duration_s", "lat", "long", "ongoing",
}  # fmt: skip


def _poner_reloj(monkeypatch, paso=timedelta()):
    """El `now` de los reportes empieza en `AHORA` y avanza `paso` en cada lectura."""
    lecturas = 0

    class Reloj(datetime):
        @classmethod
        def now(cls, tz=None):
            nonlocal lecturas
            momento = AHORA + paso * lecturas
            lecturas += 1
            return momento if tz is None else momento.astimezone(tz)

    monkeypatch.setattr(reports, "datetime", Reloj)


@pytest.fixture(autouse=True)
def reloj(monkeypatch):
    _poner_reloj(monkeypatch)


@pytest.fixture(autouse=True)
def camion(db_session, test_org, test_truck):
    test_org.stale_after_min = 10
    test_org.speed_limit_kmh = 90
    db_session.commit()
    return test_truck


def _reportar(db, velocidad, *segundos, camion_id=1):
    """Un punto en cada instante, en segundos desde `AHORA` (negativo: hacia atrás)."""
    for s in segundos:
        db.add(
            TrackingPoint(
                truck_id=camion_id, lat=-31.4, long=-64.18, speed=velocidad, heading=90,
                recorded_at=AHORA + timedelta(seconds=s),
            )
        )  # fmt: skip
    db.commit()


def _tramo(db, path, ultimo, *, dura=150, camion_id=1):
    """Un tramo que cuenta en ese reporte, un punto cada 30 s, y termina en `ultimo`."""
    _reportar(
        db, VELOCIDAD[path], *(ultimo - s for s in range(0, dura + 1, 30)), camion_id=camion_id
    )


def _get(client, path, *, desde=-3 * 3600, hasta=0, **params):
    respuesta = client.get(
        f"/reports/{path}",
        params={
            "from": (AHORA + timedelta(seconds=desde)).isoformat(),
            "to": (AHORA + timedelta(seconds=hasta)).isoformat(),
            **params,
        },
    )
    assert respuesta.status_code == 200, respuesta.text
    return respuesta


def _en_curso(client, path, **params):
    """`ongoing` de cada fila, de la más nueva a la más vieja."""
    valores = [f["ongoing"] for f in _get(client, path, **params).json()]
    assert all(type(v) is bool for v in valores)
    return valores


def _segundo(texto):
    return (datetime.fromisoformat(texto) - AHORA).total_seconds()


def test_valor_del_margen():
    assert reports.ONGOING_MARGIN == timedelta(seconds=60)


# --- cuánto hace del último punto -------------------------------------------


@pytest.mark.parametrize(
    ("umbral_min", "atras", "esperado"),
    [
        pytest.param(10, 0, True, id="recien"),
        pytest.param(10, 10 * MIN, True, id="justo-en-el-umbral"),
        pytest.param(10, 10 * MIN + 0.5, False, id="medio-segundo-mas"),
        pytest.param(10, 10 * MIN + 1, False, id="un-segundo-mas"),
        pytest.param(2, 2 * MIN, True, id="umbral-minimo-justo"),
        pytest.param(2, 2 * MIN + 1, False, id="umbral-minimo-un-segundo-mas"),
        pytest.param(30, 30 * MIN, True, id="umbral-largo-justo"),
        pytest.param(30, 30 * MIN + 1, False, id="umbral-largo-un-segundo-mas"),
    ],
)
def test_detencion_segun_el_umbral_de_la_organizacion(
    admin_client, db_session, test_org, umbral_min, atras, esperado
):
    test_org.stale_after_min = umbral_min
    _tramo(db_session, "stops", -atras)
    assert _en_curso(admin_client, "stops") == [esperado]


@pytest.mark.parametrize(
    ("atras", "esperado"),
    [
        pytest.param(0, True, id="recien"),
        pytest.param(60, True, id="justo-60"),
        pytest.param(60.5, False, id="60-y-medio"),
        pytest.param(61, False, id="61"),
    ],
)
@pytest.mark.parametrize("umbral_min", [2, 30])
def test_exceso_a_60_segundos_sin_importar_el_umbral_de_la_organizacion(
    admin_client, db_session, test_org, umbral_min, atras, esperado
):
    test_org.stale_after_min = umbral_min
    _tramo(db_session, "speeding", -atras)
    assert _en_curso(admin_client, "speeding") == [esperado]


def test_platform_admin_usa_el_umbral_de_la_duenia(platform_client, db_session, test_org2):
    """Mismos puntos en las tres: vale el umbral de cada dueña y no el de quien mira."""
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
        _tramo(db_session, "stops", -15 * MIN, camion_id=camion_id)

    filas = _get(platform_client, "stops").json()
    assert {f["plate"]: f["ongoing"] for f in filas} == {
        "TEST123": False,
        "BBB222": True,
        "CCC333": False,
    }


@AMBOS
@pytest.mark.parametrize("adelanto", [30, 3 * 3600])
def test_un_ultimo_punto_en_el_futuro_no_lo_impide(admin_client, db_session, path, adelanto):
    _tramo(db_session, path, adelanto)
    (fila,) = _get(admin_client, path, hasta=adelanto + 60).json()
    assert fila["ongoing"] is True
    assert _segundo(fila["end_at"]) == adelanto


@AMBOS
def test_los_puntos_futuros_fuera_del_periodo_no_cuentan(admin_client, db_session, path):
    _tramo(db_session, path, 300, dura=600)
    (fila,) = _get(admin_client, path, hasta=0).json()
    assert fila["ongoing"] is True
    assert _segundo(fila["end_at"]) == 0


# --- hasta dónde llega el período -------------------------------------------


@AMBOS
@pytest.mark.parametrize(
    ("hasta", "esperado"),
    [
        pytest.param(3600, True, id="termina-en-el-futuro"),
        pytest.param(0, True, id="termina-ahora"),
        pytest.param(-60, True, id="justo-en-el-margen"),
        pytest.param(-60.5, False, id="medio-segundo-antes-del-margen"),
        pytest.param(-61, False, id="un-segundo-antes-del-margen"),
        pytest.param(-5 * MIN, False, id="termino-antes"),
    ],
)
def test_el_periodo_tiene_que_llegar_hasta_ahora(
    admin_client, db_session, path, hasta, esperado
):
    """El camión sigue igual después del período: lo que decide es dónde termina."""
    _tramo(db_session, path, min(hasta, 0), dura=600)
    _reportar(db_session, VELOCIDAD[path], *range(int(min(hasta, 0)) + 1, 0, 30))
    assert _en_curso(admin_client, path, hasta=hasta) == [esperado]


@AMBOS
def test_por_defecto_el_periodo_llega_hasta_ahora(admin_client, db_session, path):
    _tramo(db_session, path, -30)
    respuesta = admin_client.get(f"/reports/{path}")
    assert respuesta.status_code == 200, respuesta.text
    assert [f["ongoing"] for f in respuesta.json()] == [True]


@AMBOS
def test_un_tramo_recortado_al_inicio_puede_seguir_en_curso(admin_client, db_session, path):
    _tramo(db_session, path, 0, dura=1200)
    (fila,) = _get(admin_client, path, desde=-600).json()
    assert fila["ongoing"] is True
    assert (_segundo(fila["start_at"]), fila["duration_s"]) == (-600, 600)


# --- el tramo tiene que ser lo último del camión -----------------------------


@pytest.mark.parametrize(
    ("path", "ultimo", "despues"),
    [
        pytest.param("stops", -30, [(-10, 40.0)], id="detencion-y-un-punto-andando"),
        pytest.param("stops", -250, [(60, DETENIDO)], id="detencion-corte-y-un-punto-detenido"),
        pytest.param("speeding", -30, [(-10, LENTO)], id="exceso-y-un-punto-lento"),
        pytest.param("speeding", -30, [(-10, 90.0)], id="exceso-y-un-punto-en-el-limite"),
        pytest.param("speeding", -59, [(2, RAPIDO)], id="exceso-corte-y-un-punto-rapido"),
    ],
)
def test_un_tramo_que_ya_termino(
    admin_client, db_session, test_org, path, ultimo, despues
):
    """El último punto del tramo es reciente, pero después hubo otro que no lo continúa."""
    # Con 5 min, los 310 s del segundo caso cortan el tramo sin que haya quedado viejo.
    test_org.stale_after_min = 5
    _tramo(db_session, path, ultimo)
    for segundo, velocidad in despues:
        _reportar(db_session, velocidad, segundo)
    assert _en_curso(admin_client, path, hasta=60) == [False]


@AMBOS
def test_de_dos_tramos_solo_el_ultimo_sigue(admin_client, db_session, path):
    _tramo(db_session, path, -230)
    _reportar(db_session, 40.0, -200)
    _tramo(db_session, path, -10)
    assert _en_curso(admin_client, path) == [True, False]


@AMBOS
def test_los_puntos_de_otro_camion_no_lo_terminan(admin_client, db_session, test_org, path):
    db_session.add(Truck(id=2, plate="AAA111", organization_id=test_org.id))
    db_session.commit()
    _tramo(db_session, path, -40)
    _reportar(db_session, 40.0, -30, -20, -10, camion_id=2)
    assert _en_curso(admin_client, path) == [True]


@AMBOS
def test_el_ahora_es_uno_solo_para_todos_los_camiones(
    admin_client, db_session, test_org, monkeypatch, path
):
    """Con un reloj que avanza 10 s en cada lectura, tomarlo por camión daría filas distintas.

    El último punto queda a 30 s del umbral: una sola lectura (y hasta tres más en otra
    parte del pedido) da siempre true; una por cada uno de los ocho camiones, no.
    """
    test_org.stale_after_min = 2
    db_session.add_all(
        [Truck(id=i, plate=f"AAA11{i}", organization_id=test_org.id) for i in range(2, 9)]
    )
    db_session.commit()
    for camion_id in range(1, 9):
        _tramo(db_session, path, {"stops": -90, "speeding": -30}[path], camion_id=camion_id)
    _poner_reloj(monkeypatch, paso=timedelta(seconds=10))

    assert _en_curso(admin_client, path, hasta=3600) == [True] * 8


# --- lo demás no cambia -----------------------------------------------------


@AMBOS
def test_en_curso_no_estira_el_fin_ni_la_duracion(admin_client, db_session, path):
    _tramo(db_session, path, -45)
    (fila,) = _get(admin_client, path).json()
    assert fila["ongoing"] is True
    assert (_segundo(fila["start_at"]), _segundo(fila["end_at"])) == (-195, -45)
    assert fila["duration_s"] == 150
    if path == "stops":
        assert set(fila) == CAMPOS_DETENCION


def test_en_curso_no_relaja_lo_que_cuenta(admin_client, db_session):
    """Dos minutos justos es detención; menos no, aunque el camión siga detenido."""
    _reportar(db_session, DETENIDO, -119, -60, 0)
    assert _get(admin_client, "stops").json() == []
    _reportar(db_session, DETENIDO, -120)
    assert _en_curso(admin_client, "stops") == [True]


@pytest.mark.parametrize(
    ("path", "esperado"),
    [
        pytest.param(
            "stops",
            [
                [
                    "Patente",
                    "Inicio (hora de Córdoba)",
                    "Fin (hora de Córdoba)",
                    "Duración (h:mm:ss)",
                    "Latitud",
                    "Longitud",
                ],
                [
                    "TEST123", "05/03/2026 11:57:00", "05/03/2026 11:59:30", "0:02:30",
                    "-31,400000", "-64,180000",
                ],
            ],
            id="stops",
        ),
        pytest.param(
            "speeding",
            [
                [
                    "Patente",
                    "Inicio (hora de Córdoba)",
                    "Fin (hora de Córdoba)",
                    "Duración (h:mm:ss)",
                    "Velocidad máxima (km/h)",
                    "Límite (km/h)",
                    "Hora del pico (hora de Córdoba)",
                    "Latitud",
                    "Longitud",
                ],
                [
                    "TEST123", "05/03/2026 11:57:00", "05/03/2026 11:59:30", "0:02:30",
                    "100,0", "90", "05/03/2026 11:57:00", "-31,400000", "-64,180000",
                ],
            ],
            id="speeding",
        ),
    ],
)  # fmt: skip
def test_el_csv_no_cambia(admin_client, db_session, path, esperado):
    _tramo(db_session, path, -30)
    assert _en_curso(admin_client, path) == [True]

    texto = _get(admin_client, path, format="csv").content.decode("utf-8-sig")
    assert list(csv.reader(io.StringIO(texto), delimiter=";")) == esperado


def test_ni_los_recorridos_ni_el_resumen_lo_informan(admin_client, db_session):
    for i in range(6):
        db_session.add(
            TrackingPoint(
                truck_id=1, lat=-31.5 + 0.001 * i, long=-64.18, speed=40, heading=90,
                recorded_at=AHORA + timedelta(seconds=30 * i - 400),
            )
        )  # fmt: skip
    _tramo(db_session, "stops", 0)

    assert _en_curso(admin_client, "stops") == [True]
    for path in ("drives", "summary"):
        (fila,) = _get(admin_client, path).json()
        assert "ongoing" not in fila, path
