"""Tiempo sin datos del resumen (`no_data_s`): cuánto del período no reportó cada camión."""

import csv
import io
from datetime import UTC, datetime, timedelta

import pytest

from source.models.truck import TrackingPoint, Truck

# Período fijo y pasado; el reloj sólo interviene en los tests de «ahora».
DESDE = datetime(2026, 3, 5, 12, 0, tzinfo=UTC)
MIN = 60


@pytest.fixture()
def camion(db_session, test_org):
    """Camión de una organización con umbral de 10 minutos."""
    test_org.stale_after_min = 10
    fila = Truck(id=1, plate="AAA111", organization_id=test_org.id)
    db_session.add(fila)
    db_session.commit()
    return fila


def _reportar(db, camion_id, segundos, desde=DESDE, speed=0.0):
    """Un punto en cada instante, dado en segundos desde `desde`."""
    for s in segundos:
        db.add(
            TrackingPoint(
                truck_id=camion_id,
                lat=-31.4,
                long=-64.18,
                speed=speed,
                heading=90,
                recorded_at=desde + timedelta(seconds=s),
            )
        )
    db.commit()


def _resumen(client, desde=DESDE, dura=3600, **params):
    """Filas del resumen por patente."""
    hasta = desde + timedelta(seconds=dura)
    respuesta = client.get(
        "/reports/summary", params={"from": desde.isoformat(), "to": hasta.isoformat(), **params}
    )
    assert respuesta.status_code == 200, respuesta.text
    return {f["plate"]: f for f in respuesta.json()}


def _sin_datos(client, **params):
    valor = _resumen(client, **params)["AAA111"]["no_data_s"]
    assert type(valor) is int and valor >= 0
    return valor


def _cada(paso, desde, hasta):
    return range(desde * MIN, hasta * MIN + 1, paso * MIN)


# --- intervalos -------------------------------------------------------------


@pytest.mark.parametrize(
    ("segundos", "esperado"),
    [
        pytest.param([*_cada(5, 0, 60)], 0, id="reporto-siempre"),
        pytest.param([*_cada(5, 0, 20), *_cada(5, 45, 60)], 25 * MIN, id="corte-interior"),
        pytest.param([*_cada(5, 15, 60)], 15 * MIN, id="corte-al-inicio"),
        pytest.param([*_cada(5, 0, 40)], 20 * MIN, id="corte-al-final"),
        pytest.param(
            [*_cada(5, 11, 21), *_cada(5, 33, 48)], (11 + 12 + 12) * MIN, id="los-tres-se-suman"
        ),
        pytest.param([*_cada(5, 0, 10), *_cada(5, 22, 32), *_cada(5, 45, 60)], 25 * MIN, id="dos-interiores"),
        pytest.param([*_cada(10, 0, 60)], 0, id="igual-al-umbral"),
        pytest.param([*_cada(5, 10, 50)], 0, id="extremos-iguales-al-umbral"),
        pytest.param([*_cada(5, 0, 20), 1801, *_cada(5, 35, 60)], 601, id="un-segundo-mas"),
        pytest.param([601, *_cada(5, 15, 60)], 601, id="un-segundo-mas-al-inicio"),
        pytest.param([*_cada(5, 0, 45), 2999], 601, id="un-segundo-mas-al-final"),
    ],
)
def test_suma_enteros_los_intervalos_mayores_al_umbral(
    admin_client, db_session, camion, segundos, esperado
):
    _reportar(db_session, camion.id, segundos)
    assert _sin_datos(admin_client) == esperado


def test_supera_el_umbral_por_menos_de_un_segundo(admin_client, db_session, camion):
    _reportar(db_session, camion.id, [0, 300, 900.5])
    # 600,5 s: es mayor al umbral. El contrato no fija el redondeo.
    assert _sin_datos(admin_client, dura=900 + MIN) in (600, 601)


def test_los_puntos_se_ordenan_por_hora_de_medicion(admin_client, db_session, camion):
    """Un equipo sin conexión manda después lo que midió antes."""
    _reportar(db_session, camion.id, [*_cada(5, 40, 60), *_cada(5, 0, 20)])
    assert _sin_datos(admin_client) == 20 * MIN


def test_no_depende_de_la_velocidad(admin_client, db_session, camion):
    _reportar(db_session, camion.id, _cada(5, 0, 20), speed=50.0)
    _reportar(db_session, camion.id, _cada(5, 45, 60), speed=50.0)
    assert _sin_datos(admin_client) == 25 * MIN


# --- pocos puntos o ninguno -------------------------------------------------


@pytest.mark.parametrize("dura", [3600, 600, 300, 1])
def test_sin_puntos_vale_todo_el_periodo(admin_client, camion, dura):
    """También si el período es más corto que el umbral."""
    assert _sin_datos(admin_client, dura=dura) == dura


@pytest.mark.parametrize(
    ("segundo", "dura", "esperado"),
    [
        (1800, 3600, 3600),
        (300, 3600, 3300),
        (3300, 3600, 3300),
        (0, 3600, 3600),
        (3600, 3600, 3600),
        (600, 1200, 0),
        (150, 300, 0),
    ],
)
def test_un_unico_punto(admin_client, db_session, camion, segundo, dura, esperado):
    _reportar(db_session, camion.id, [segundo])
    assert _sin_datos(admin_client, dura=dura) == esperado


def test_los_puntos_fuera_del_periodo_no_cuentan(admin_client, db_session, camion):
    _reportar(db_session, camion.id, [-60, -1, 3601, 3660])
    assert _sin_datos(admin_client) == 3600


# --- de quién es cada camión ------------------------------------------------


@pytest.mark.parametrize(("umbral", "esperado"), [(2, 25 * MIN), (24, 25 * MIN), (25, 0), (30, 0)])
def test_usa_el_umbral_de_la_organizacion(
    admin_client, db_session, test_org, camion, umbral, esperado
):
    test_org.stale_after_min = umbral
    _reportar(db_session, camion.id, [*_cada(1, 0, 20), *_cada(1, 45, 60)])
    assert _sin_datos(admin_client) == esperado


def test_platform_admin_usa_el_umbral_de_cada_duenia(
    platform_client, db_session, test_org2, camion
):
    """Mismos puntos, distinto umbral: vale el de la dueña y no el de quien mira."""
    test_org2.stale_after_min = 30
    db_session.add(Truck(id=2, plate="BBB222", organization_id=test_org2.id))
    db_session.commit()
    for camion_id in (1, 2):
        _reportar(db_session, camion_id, [*_cada(5, 0, 20), *_cada(5, 45, 60)])

    filas = _resumen(platform_client)
    assert filas["AAA111"]["no_data_s"] == 25 * MIN
    assert filas["BBB222"]["no_data_s"] == 0
    assert _resumen(platform_client, truck_id=2)["BBB222"]["no_data_s"] == 0


def test_cada_camion_tiene_su_propia_cuenta(admin_client, db_session, test_org, camion):
    db_session.add_all(
        [
            Truck(id=2, plate="BBB222", organization_id=test_org.id),
            Truck(id=3, plate="CCC333", organization_id=test_org.id),
        ]
    )
    db_session.commit()
    _reportar(db_session, 1, _cada(5, 0, 30))
    _reportar(db_session, 2, _cada(5, 30, 60))

    filas = _resumen(admin_client)
    assert {p: f["no_data_s"] for p, f in filas.items()} == {
        "AAA111": 1800,
        "BBB222": 1800,
        "CCC333": 3600,
    }
    assert _resumen(admin_client, truck_id=2)["BBB222"]["no_data_s"] == 1800


def test_lo_anterior_a_la_transferencia_cuenta_como_sin_datos(admin_client, db_session, camion):
    """El usuario no ve esos puntos y `inicio` es siempre el del período."""
    camion.organization_since = DESDE + timedelta(minutes=30)
    _reportar(db_session, camion.id, _cada(5, 0, 60))
    assert _sin_datos(admin_client) == 30 * MIN


# --- el futuro no cuenta ----------------------------------------------------


def _hasta_ahora(client, desde, **params):
    """`no_data_s` y los límites entre los que tiene que estar «ahora - desde»."""
    antes = datetime.now(UTC)
    valor = _sin_datos(client, desde=desde, **params)
    despues = datetime.now(UTC)
    return valor, int((antes - desde).total_seconds()), int((despues - desde).total_seconds()) + 1


@pytest.mark.parametrize("con_punto_futuro", [False, True])
def test_un_periodo_que_termina_en_el_futuro_cuenta_hasta_ahora(
    admin_client, db_session, camion, con_punto_futuro
):
    desde = datetime.now(UTC) - timedelta(hours=2)
    if con_punto_futuro:  # un equipo con el reloj adelantado
        _reportar(db_session, camion.id, [5 * 3600], desde=desde)
    valor, minimo, maximo = _hasta_ahora(admin_client, desde, dura=10 * 3600)
    assert minimo <= valor <= maximo


def test_el_ultimo_intervalo_se_mide_contra_ahora(admin_client, db_session, camion):
    desde = datetime.now(UTC) - timedelta(hours=1)
    # El último punto es de hace 5 minutos: no llega al umbral aunque el período siga 9 h.
    _reportar(db_session, camion.id, _cada(5, 0, 55), desde=desde)
    assert _sin_datos(admin_client, desde=desde, dura=10 * 3600) == 0


def test_un_corte_en_curso_cuenta_hasta_ahora(admin_client, db_session, camion):
    desde = datetime.now(UTC) - timedelta(hours=1)
    _reportar(db_session, camion.id, _cada(5, 0, 20), desde=desde)
    valor, minimo, maximo = _hasta_ahora(admin_client, desde, dura=10 * 3600)
    assert minimo - 20 * MIN <= valor <= maximo - 20 * MIN


def test_un_periodo_futuro_vale_cero(admin_client, camion):
    assert _sin_datos(admin_client, desde=datetime.now(UTC) + timedelta(days=1)) == 0


# --- lo que no cambia -------------------------------------------------------


def _jornada(db, camion_id):
    """2 min andando, 5 detenido, un corte de 30 y otros 2 min andando."""
    momentos = [(10 * i, 40.0) for i in range(13)]
    momentos += [(150 + 30 * i, 0.0) for i in range(11)]
    momentos += [(2250 + 10 * i, 40.0) for i in range(13)]
    for i, (s, speed) in enumerate(momentos):
        db.add(
            TrackingPoint(
                truck_id=camion_id,
                lat=-31.4 + 0.001 * i,
                long=-64.18,
                speed=speed,
                heading=90,
                recorded_at=DESDE + timedelta(seconds=s),
            )
        )
    db.commit()


def test_movimiento_y_detencion_no_cambian(admin_client, db_session, camion):
    """El corte no se suma a la detención ni al movimiento."""
    _jornada(db_session, camion.id)
    fila = _resumen(admin_client)["AAA111"]
    assert (fila["moving_s"], fila["stopped_s"]) == (240, 300)
    assert (fila["drives"], fila["stops"], fila["points"]) == (2, 1, 37)


def test_el_corte_va_aparte_de_la_detencion(admin_client, db_session, camion):
    _jornada(db_session, camion.id)
    # El corte de 450 a 2250 y el final, de 2370 a 3600.
    assert _sin_datos(admin_client) == 1800 + 1230


def test_el_csv_no_cambia(admin_client, db_session, camion):
    _jornada(db_session, camion.id)
    respuesta = admin_client.get(
        "/reports/summary",
        params={
            "from": DESDE.isoformat(),
            "to": (DESDE + timedelta(hours=1)).isoformat(),
            "format": "csv",
        },
    )
    filas = list(csv.reader(io.StringIO(respuesta.content.decode("utf-8-sig")), delimiter=";"))
    assert filas[0] == [
        "Patente",
        "Puntos",
        "Primer punto (hora de Córdoba)",
        "Último punto (hora de Córdoba)",
        "Distancia (km)",
        "Velocidad media (km/h)",
        "Velocidad máxima (km/h)",
        "En movimiento (h:mm:ss)",
        "Detenido (h:mm:ss)",
        "Recorridos",
        "Detenciones",
    ]
    assert len(filas) == 2
    fila = filas[1]
    assert fila[:4] == ["AAA111", "37", "05/03/2026 09:00:00", "05/03/2026 09:39:30"]
    assert fila[6:] == ["40,0", "0:04:00", "0:05:00", "2", "1"]


def test_los_demas_campos_del_json_siguen_igual(admin_client, camion):
    assert set(_resumen(admin_client)["AAA111"]) - {"no_data_s"} == {
        "truck_id",
        "plate",
        "points",
        "first_at",
        "last_at",
        "distance_m",
        "avg_speed_kmh",
        "max_speed_kmh",
        "moving_s",
        "stopped_s",
        "drives",
        "stops",
        "speeding",
    }
