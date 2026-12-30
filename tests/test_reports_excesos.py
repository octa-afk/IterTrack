"""Excesos de velocidad (`/reports/speeding`) y su cuenta en el resumen (`speeding`)."""

import csv
import io
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

import source.services.reports as reports
from source.main import app
from source.models.organization import Organization
from source.models.truck import TrackingPoint, Truck
from source.services.auth import get_current_user

# Un período fijo y pasado: ningún resultado depende del reloj.
DESDE = datetime(2026, 3, 5, 12, 0, tzinfo=UTC)
HASTA = DESDE + timedelta(hours=1)
LIMITE = 90
RAPIDO = 100.0
LENTO = 60.0
CAMPOS = {
    "truck_id",
    "plate",
    "start_at",
    "end_at",
    "duration_s",
    "max_speed_kmh",
    "limit_kmh",
    "lat",
    "long",
    "peak_at",
    "ongoing",
}


@pytest.fixture(autouse=True)
def limite(db_session, test_org):
    test_org.speed_limit_kmh = LIMITE
    db_session.commit()


def _momento(segundo) -> datetime:
    return DESDE + timedelta(seconds=segundo)


def _camion(db, organizacion, camion_id, patente, **datos):
    db.add(Truck(id=camion_id, plate=patente, organization_id=organizacion.id, **datos))
    db.commit()


def _puntos(db, puntos, camion_id=1):
    """`(segundo, velocidad)` desde `DESDE`; cada punto tiene una posición distinta."""
    for i, (segundo, velocidad) in enumerate(puntos):
        db.add(
            TrackingPoint(
                truck_id=camion_id,
                lat=-31.4 + 0.001 * i,
                long=-64.18 + 0.002 * i,
                speed=velocidad,
                heading=90,
                recorded_at=_momento(segundo),
            )
        )
    db.commit()


def _rapidos(*segundos):
    return [(s, RAPIDO) for s in segundos]


def _get(client, path="speeding", **params):
    periodo = {"from": DESDE.isoformat(), "to": HASTA.isoformat()}
    return client.get(f"/reports/{path}", params={**periodo, **params})


def _excesos(client, **params):
    respuesta = _get(client, **params)
    assert respuesta.status_code == 200, respuesta.text
    return respuesta.json()


def _segundo(texto) -> float:
    """Segundos desde `DESDE`; falla si la fecha viene sin zona."""
    return (datetime.fromisoformat(texto) - DESDE).total_seconds()


def _tramos(client, **params):
    """Inicio y fin de cada exceso, del más viejo al más nuevo."""
    filas = _excesos(client, **params)
    return [(_segundo(f["start_at"]), _segundo(f["end_at"])) for f in reversed(filas)]


def _cuenta(client, **params):
    """`speeding` del resumen por patente."""
    respuesta = _get(client, "summary", **params)
    assert respuesta.status_code == 200, respuesta.text
    return {f["plate"]: f["speeding"] for f in respuesta.json()}


def _filas_csv(respuesta):
    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.headers["content-type"].startswith("text/csv")
    assert respuesta.content.startswith(b"\xef\xbb\xbf")  # BOM para Excel
    return list(csv.reader(io.StringIO(respuesta.content.decode("utf-8-sig")), delimiter=";"))


# --- la regla ---------------------------------------------------------------


def test_valores_de_los_umbrales():
    assert reports.MIN_SPEEDING == timedelta(seconds=20)
    assert reports.MIN_SPEEDING_POINTS == 3
    assert reports.MAX_SPEEDING_GAP == timedelta(seconds=60)


@pytest.mark.parametrize(
    ("puntos", "esperado"),
    [
        pytest.param([], [], id="sin-puntos"),
        pytest.param([(s, LENTO) for s in range(0, 60, 10)], [], id="nunca-excede"),
        # Límite: estricto.
        pytest.param([(s, 90.0) for s in range(0, 60, 10)], [], id="igual-al-limite"),
        pytest.param([(s, 90.1) for s in (0, 10, 20)], [(0, 20)], id="apenas-sobre-el-limite"),
        # Cantidad de puntos.
        pytest.param([(0, LENTO), (10, 150.0), (20, LENTO)], [], id="salto-aislado"),
        pytest.param([(0, 150.0)], [], id="unico-punto"),
        pytest.param(_rapidos(0, 50), [], id="dos-puntos"),
        pytest.param(_rapidos(0, 25, 50), [(0, 50)], id="tres-puntos"),
        # Duración.
        pytest.param(_rapidos(0, 10, 19), [], id="19-segundos"),
        pytest.param(_rapidos(0, 10, 19.9), [], id="casi-20-segundos"),
        pytest.param(_rapidos(0, 10, 20), [(0, 20)], id="20-segundos"),
        pytest.param(_rapidos(*range(20)), [], id="muchos-puntos-en-19-segundos"),
        # Corte sin datos.
        pytest.param(_rapidos(0, 10, 20, 80, 90, 100), [(0, 100)], id="corte-de-60"),
        pytest.param(_rapidos(0, 10, 20, 81, 91, 101), [(0, 20), (81, 101)], id="corte-de-61"),
        pytest.param(
            _rapidos(0, 10, 20, 80.5, 90, 101), [(0, 20), (80.5, 101)], id="corte-de-60-y-medio"
        ),
        pytest.param(_rapidos(0, 60, 120), [(0, 120)], id="todos-a-60"),
        pytest.param(_rapidos(0, 61, 122), [], id="todos-a-61"),
        pytest.param(_rapidos(0, 10, 71, 81), [], id="el-corte-deja-dos-pedazos-cortos"),
        pytest.param(_rapidos(0, 10, 71, 81, 91), [(71, 91)], id="sobrevive-un-pedazo"),
        # Un punto que no excede.
        pytest.param(
            [*_rapidos(0, 10, 20), (30, LENTO), *_rapidos(40, 50, 60)],
            [(0, 20), (40, 60)],
            id="un-punto-lento-parte",
        ),
        pytest.param(
            [*_rapidos(0, 10, 20), (30, 90.0), *_rapidos(40, 50, 60)],
            [(0, 20), (40, 60)],
            id="un-punto-igual-al-limite-parte",
        ),
        pytest.param(
            [*_rapidos(0, 10), (15, LENTO), *_rapidos(20, 30)], [], id="partida-no-alcanza"
        ),
        pytest.param(
            [(0, LENTO), *_rapidos(10, 20, 30), (40, LENTO)],
            [(10, 30)],
            id="los-puntos-lentos-no-entran",
        ),
    ],
)
def test_que_cuenta_como_exceso(admin_client, db_session, test_truck, puntos, esperado):
    _puntos(db_session, puntos)

    assert _tramos(admin_client) == esperado
    assert _cuenta(admin_client) == {"TEST123": len(esperado)}  # la misma regla


def test_los_puntos_se_ordenan_por_hora_de_medicion(admin_client, db_session, test_truck):
    """Un equipo sin conexión manda después lo que midió antes."""
    _puntos(db_session, [*_rapidos(40, 50), (30, LENTO), *_rapidos(20, 0, 10)])
    assert _tramos(admin_client) == [(0, 20)]


def test_los_umbrales_de_estado_no_influyen(admin_client, db_session, test_org, test_truck):
    test_org.stale_after_min = 30
    _puntos(db_session, _rapidos(0, 10, 20, 81, 91, 101))
    assert _tramos(admin_client) == [(0, 20), (81, 101)]


# --- la fila ----------------------------------------------------------------


def test_datos_de_un_exceso(admin_client, db_session, test_truck):
    _puntos(db_session, [(0, LENTO), (10, 95.0), (20, 120.5), (45, 110.0), (55, LENTO)])

    (fila,) = _excesos(admin_client)
    assert set(fila) == CAMPOS
    assert (fila["truck_id"], fila["plate"]) == (1, "TEST123")
    assert (_segundo(fila["start_at"]), _segundo(fila["end_at"])) == (10, 45)
    assert fila["duration_s"] == 35 and type(fila["duration_s"]) is int
    assert fila["max_speed_kmh"] == 120.5
    assert fila["limit_kmh"] == LIMITE and type(fila["limit_kmh"]) is int
    # La posición y la hora son las del punto más rápido, no las del primero.
    assert _segundo(fila["peak_at"]) == 20
    assert (fila["lat"], fila["long"]) == pytest.approx((-31.398, -64.176))


@pytest.mark.parametrize(
    ("velocidades", "indice"),
    [
        pytest.param([130.0, 110.0, 100.0, 95.0], 0, id="al-principio"),
        pytest.param([95.0, 100.0, 110.0, 130.0], 3, id="al-final"),
        pytest.param([100.0, 130.0, 130.0, 110.0], 1, id="empate-seguido"),
        pytest.param([100.0, 130.0, 110.0, 130.0], 1, id="empate-separado"),
        pytest.param([130.0, 130.0, 130.0, 130.0], 0, id="todos-iguales"),
    ],
)
def test_pico_y_empate(admin_client, db_session, test_truck, velocidades, indice):
    _puntos(db_session, [(10 * i, v) for i, v in enumerate(velocidades)])

    (fila,) = _excesos(admin_client)
    assert fila["max_speed_kmh"] == 130
    assert _segundo(fila["peak_at"]) == 10 * indice
    assert fila["lat"] == pytest.approx(-31.4 + 0.001 * indice)
    assert fila["long"] == pytest.approx(-64.18 + 0.002 * indice)


def test_cada_exceso_tiene_su_pico(admin_client, db_session, test_truck):
    _puntos(
        db_session,
        [(0, 100.0), (10, 140.0), (20, 100.0), (30, LENTO), (40, 95.0), (50, 96.0), (60, 97.0)],
    )
    nuevo, viejo = _excesos(admin_client)
    assert (viejo["max_speed_kmh"], _segundo(viejo["peak_at"])) == (140, 10)
    assert (nuevo["max_speed_kmh"], _segundo(nuevo["peak_at"])) == (97, 60)


def test_del_mas_nuevo_al_mas_viejo_entre_camiones(
    admin_client, db_session, test_org, test_truck
):
    """Ordena por inicio: ni por fin, ni por patente, ni agrupado por camión."""
    _camion(db_session, test_org, 2, "AAA111")
    _puntos(db_session, [*_rapidos(*range(0, 201, 10)), (210, LENTO), *_rapidos(400, 410, 420)])
    _puntos(db_session, _rapidos(50, 60, 70), camion_id=2)

    filas = _excesos(admin_client)
    assert [(f["plate"], _segundo(f["start_at"])) for f in filas] == [
        ("TEST123", 400),
        ("AAA111", 50),
        ("TEST123", 0),
    ]


def test_los_puntos_de_dos_camiones_no_forman_una_racha(
    admin_client, db_session, test_org, test_truck
):
    _camion(db_session, test_org, 2, "AAA111")
    _puntos(db_session, _rapidos(0, 20))
    _puntos(db_session, _rapidos(10, 30), camion_id=2)

    assert _excesos(admin_client) == []
    assert _cuenta(admin_client) == {"AAA111": 0, "TEST123": 0}


# --- período ----------------------------------------------------------------


def test_un_exceso_que_cruza_el_borde_queda_recortado(admin_client, db_session, test_truck):
    # El pico de todo el exceso queda afuera: vale el de adentro.
    puntos = [(s, 105.0 if s == 50 else RAPIDO) for s in range(0, 101, 10)]
    _puntos(db_session, [*puntos, (105, 160.0)])
    periodo = {"from": _momento(30).isoformat(), "to": _momento(70).isoformat()}

    (fila,) = _excesos(admin_client, **periodo)
    assert (_segundo(fila["start_at"]), _segundo(fila["end_at"])) == (30, 70)
    assert (fila["duration_s"], fila["max_speed_kmh"]) == (40, 105)
    assert _segundo(fila["peak_at"]) == 50
    assert _cuenta(admin_client, **periodo) == {"TEST123": 1}


@pytest.mark.parametrize(
    ("desde", "hasta", "esperado"),
    [
        pytest.param(30, 50, [(30, 50)], id="los-extremos-entran"),
        pytest.param(31, 50, [], id="quedan-dos-puntos"),
        pytest.param(30, 49, [], id="quedan-diez-segundos"),
        pytest.param(200, 300, [], id="fuera-del-periodo"),
    ],
)
def test_lo_recortado_tiene_que_alcanzar(
    admin_client, db_session, test_truck, desde, hasta, esperado
):
    _puntos(db_session, _rapidos(*range(0, 101, 10)))
    periodo = {"from": _momento(desde).isoformat(), "to": _momento(hasta).isoformat()}
    assert _tramos(admin_client, **periodo) == esperado
    assert _cuenta(admin_client, **periodo) == {"TEST123": len(esperado)}


def test_por_defecto_son_las_ultimas_24_horas(admin_client, db_session, test_truck):
    ahora = datetime.now(UTC)
    for horas in (30, 2):
        inicio = ahora - timedelta(hours=horas) - DESDE
        _puntos(db_session, _rapidos(*(inicio.total_seconds() + s for s in (0, 10, 20))))

    respuesta = admin_client.get("/reports/speeding")
    assert respuesta.status_code == 200, respuesta.text
    (fila,) = respuesta.json()
    assert ahora - datetime.fromisoformat(fila["start_at"]) < timedelta(hours=3)


@pytest.mark.parametrize(
    "params",
    [
        pytest.param({"from": HASTA.isoformat(), "to": DESDE.isoformat()}, id="invertido"),
        pytest.param({"to": DESDE.isoformat()}, id="vacio"),
        pytest.param({"from": (HASTA - timedelta(days=32)).isoformat()}, id="mas-de-31-dias"),
        pytest.param({"from": "ayer"}, id="fecha-invalida"),
        pytest.param({"truck_id": "uno"}, id="camion-invalido"),
        pytest.param({"format": "xml"}, id="formato-desconocido"),
    ],
)
def test_parametros_invalidos_son_422(admin_client, test_truck, params):
    assert _get(admin_client, **params).status_code == 422


# --- límite de cada organización --------------------------------------------


def test_usa_el_limite_actual_tambien_para_lo_pasado(
    admin_client, db_session, test_org, test_truck
):
    _puntos(db_session, _rapidos(0, 10, 20))
    assert [f["limit_kmh"] for f in _excesos(admin_client)] == [90]

    test_org.speed_limit_kmh = 100  # igual a la velocidad: deja de ser exceso
    db_session.commit()
    assert _excesos(admin_client) == [] and _cuenta(admin_client) == {"TEST123": 0}

    test_org.speed_limit_kmh = 80
    db_session.commit()
    assert [f["limit_kmh"] for f in _excesos(admin_client)] == [80]


def test_platform_admin_usa_el_limite_de_cada_duenia(
    platform_client, db_session, test_org2, test_truck
):
    """Mismos puntos, distinto límite: vale el de la dueña y no el de quien mira."""
    tercera = Organization(name="Test Org 3", invitation_code="TEST-CODE-3", speed_limit_kmh=60)
    db_session.add(tercera)
    test_org2.speed_limit_kmh = 120
    db_session.commit()
    _camion(db_session, test_org2, 2, "BBB222")
    _camion(db_session, tercera, 3, "CCC333")
    for camion_id in (1, 2, 3):
        _puntos(db_session, [*_rapidos(0, 10, 20), (30, 80.0), (40, 80.0)], camion_id=camion_id)

    filas = {f["plate"]: f for f in _excesos(platform_client)}
    assert {p: (f["limit_kmh"], f["duration_s"]) for p, f in filas.items()} == {
        "TEST123": (90, 20),
        "CCC333": (60, 40),
    }
    assert _cuenta(platform_client) == {"TEST123": 1, "BBB222": 0, "CCC333": 1}
    # Lo mismo pidiendo un solo camión, de otra organización que la propia.
    assert _excesos(platform_client, truck_id=2) == []
    assert _excesos(platform_client, truck_id=3) == [filas["CCC333"]]


@contextmanager
def _consultas_de_organizaciones(db):
    halladas = []

    def consulta(_conn, _cursor, sentencia, *_resto):
        if "from organizations" in " ".join(sentencia.lower().split()):
            halladas.append(sentencia)

    motor = db.get_bind()
    event.listen(motor, "before_cursor_execute", consulta)
    try:
        yield halladas
    finally:
        event.remove(motor, "before_cursor_execute", consulta)


@pytest.mark.parametrize("path", ["speeding", "summary"])
def test_los_limites_no_se_consultan_por_camion(platform_client, db_session, test_truck, path):
    for i in range(2, 7):
        organizacion = Organization(name=f"Org {i}", invitation_code=f"CODIGO-{i}")
        db_session.add(organizacion)
        db_session.commit()
        _camion(db_session, organizacion, i, f"TR{i}")
    for i in range(1, 7):
        _puntos(db_session, _rapidos(0, 10, 20), camion_id=i)

    cuentas = []
    for params in ({"truck_id": 1}, {}):
        db_session.expire_all()  # que nada salga de lo ya leído por la sesión
        with _consultas_de_organizaciones(db_session) as halladas:
            respuesta = _get(platform_client, path, **params)
        assert respuesta.status_code == 200, respuesta.text
        cuentas.append(len(halladas))
    assert len(respuesta.json()) == 6
    if path == "summary":
        assert all(f["speeding"] == 1 for f in respuesta.json())
    assert cuentas[0] >= 1  # el espía ve la consulta: el test no pasa en falso
    assert cuentas[0] == cuentas[1]


# --- acceso y alcance -------------------------------------------------------


def test_sin_token_responde_401(db_session):
    with TestClient(app) as anonimo:
        assert anonimo.get("/reports/speeding").status_code == 401


def test_un_miembro_puede_leerlo(client, db_session, test_user, test_truck):
    app.dependency_overrides[get_current_user] = lambda: test_user
    _puntos(db_session, _rapidos(0, 10, 20))
    assert test_user.role == "member"
    assert _tramos(client) == [(0, 20)]


def test_no_se_ven_los_excesos_de_otra_organizacion(
    admin_client, db_session, test_org2, test_truck
):
    _camion(db_session, test_org2, 2, "AJENO1")
    for camion_id in (1, 2):
        _puntos(db_session, _rapidos(0, 10, 20), camion_id=camion_id)

    assert [f["plate"] for f in _excesos(admin_client)] == ["TEST123"]
    # Control: con el camión propio responde, así que el 404 no es por la ruta.
    assert len(_excesos(admin_client, truck_id=1)) == 1
    for formato in ("json", "csv"):
        ajeno = _get(admin_client, truck_id=2, format=formato)
        assert ajeno.status_code == 404 and "AJENO1" not in ajeno.text
        # Uno que no existe responde igual: no se puede averiguar cuáles hay.
        inexistente = _get(admin_client, truck_id=999, format=formato)
        assert (inexistente.status_code, inexistente.json()) == (404, ajeno.json())


def test_truck_id_filtra(admin_client, db_session, test_org, test_truck):
    _camion(db_session, test_org, 2, "AAA111")
    for camion_id in (1, 2):
        _puntos(db_session, _rapidos(0, 10, 20), camion_id=camion_id)

    assert len(_excesos(admin_client)) == 2
    assert [f["plate"] for f in _excesos(admin_client, truck_id=2)] == ["AAA111"]


def test_no_se_ve_lo_anterior_a_la_transferencia(
    admin_client, db_session, test_org, test_org2, test_truck
):
    """Un exceso de la empresa anterior no aparece y el que cruza queda recortado."""
    test_org2.speed_limit_kmh = 120
    db_session.commit()
    _camion(db_session, test_org, 2, "AAA111", organization_since=_momento(240))
    _puntos(
        db_session,
        [(0, 150.0), (10, 150.0), (20, 150.0), (30, LENTO), *_rapidos(*range(200, 301, 10))],
        camion_id=2,
    )

    assert _tramos(admin_client) == [(240, 300)]
    assert _cuenta(admin_client) == {"AAA111": 1, "TEST123": 0}


def test_platform_admin_ve_lo_anterior_a_la_transferencia(platform_client, db_session, test_org):
    """Igual que en los recorridos."""
    _camion(db_session, test_org, 2, "AAA111", organization_since=_momento(240))
    _puntos(db_session, _rapidos(*range(200, 301, 10)), camion_id=2)
    assert _tramos(platform_client) == [(200, 300)]


# --- topes de puntos (el resto, en `test_reports_topes.py`) -----------------


@pytest.mark.parametrize("formato", ["json", "csv"])
def test_demasiados_puntos_piden_acotar(
    admin_client, db_session, test_org, test_truck, monkeypatch, formato
):
    _camion(db_session, test_org, 2, "AAA111")
    for camion_id in (1, 2):
        _puntos(db_session, _rapidos(0, 10, 20, 30), camion_id=camion_id)

    monkeypatch.setattr(reports, "MAX_POINTS", 4)
    monkeypatch.setattr(reports, "MAX_POINTS_TOTAL", 8)
    assert _get(admin_client, format=formato).status_code == 200  # justo en los dos topes

    monkeypatch.setattr(reports, "MAX_POINTS_TOTAL", 7)
    respuesta = _get(admin_client, format=formato)
    assert respuesta.status_code == 422 and "elegí un camión" in respuesta.json()["detail"]
    assert _get(admin_client, format=formato, truck_id=1).status_code == 200

    monkeypatch.setattr(reports, "MAX_POINTS", 3)
    respuesta = _get(admin_client, format=formato, truck_id=1)
    assert respuesta.status_code == 422 and "TEST123" in respuesta.json()["detail"]


# --- CSV --------------------------------------------------------------------

ENCABEZADO = [
    "Patente",
    "Inicio (hora de Córdoba)",
    "Fin (hora de Córdoba)",
    "Duración (h:mm:ss)",
    "Velocidad máxima (km/h)",
    "Límite (km/h)",
    "Hora del pico (hora de Córdoba)",
    "Latitud",
    "Longitud",
]


def test_csv(admin_client, db_session, test_truck):
    _puntos(
        db_session,
        [(0, 95.0), (10, 120.5), (50, 100.0), (75, 110.0), (80, LENTO), *_rapidos(100, 110, 120)],
    )

    respuesta = _get(admin_client, format="csv")
    filas = _filas_csv(respuesta)
    assert respuesta.headers["content-disposition"].startswith('attachment; filename="excesos-')
    assert respuesta.headers["content-disposition"].endswith('.csv"')
    assert "x-truncated" not in respuesta.headers
    assert filas[0] == ENCABEZADO
    assert len(filas) == 3
    assert filas[1][1] == "05/03/2026 09:01:40"  # el más nuevo primero
    assert filas[2] == [
        "TEST123",
        "05/03/2026 09:00:00",
        "05/03/2026 09:01:15",
        "0:01:15",
        "120,5",
        "90",
        "05/03/2026 09:00:10",
        "-31,399000",
        "-64,178000",
    ]


def test_csv_sin_excesos_trae_solo_el_encabezado(admin_client, test_truck):
    assert _filas_csv(_get(admin_client, format="csv")) == [ENCABEZADO]


def test_csv_no_ejecuta_formulas(admin_client, db_session, test_org):
    _camion(db_session, test_org, 7, "=HYPERLINK(1)")
    _puntos(db_session, _rapidos(0, 10, 20), camion_id=7)
    assert _filas_csv(_get(admin_client, format="csv"))[1][0] == "'=HYPERLINK(1)"


def test_csv_truncado_agrega_nota_y_cabecera(admin_client, db_session, test_truck, monkeypatch):
    for inicio in (0, 200, 400):
        _puntos(db_session, _rapidos(inicio, inicio + 10, inicio + 20))
    monkeypatch.setattr(reports, "CSV_MAX_ROWS", 2)

    respuesta = _get(admin_client, format="csv")
    assert respuesta.headers["x-truncated"] == "true"
    filas = _filas_csv(respuesta)
    assert len(filas) == 1 + 2 + 1
    assert filas[-1][0].startswith("Se muestran las primeras 2 filas")
    assert len(_excesos(admin_client)) == 3  # el JSON sale completo


# --- resumen ----------------------------------------------------------------


def test_el_resumen_cuenta_los_excesos_de_cada_camion(
    admin_client, db_session, test_org, test_truck
):
    _camion(db_session, test_org, 2, "AAA111")
    _camion(db_session, test_org, 3, "SINDAT")
    _puntos(db_session, _rapidos(0, 10, 20, 200, 210, 220, 400, 410, 420))
    _puntos(db_session, _rapidos(0, 10, 20), camion_id=2)

    cuenta = _cuenta(admin_client)
    assert cuenta == {"AAA111": 1, "SINDAT": 0, "TEST123": 3}
    assert all(type(n) is int for n in cuenta.values())
    assert _cuenta(admin_client, truck_id=1) == {"TEST123": 3}
    assert len(_excesos(admin_client)) == 4


def test_un_salto_aislado_sigue_en_la_maxima_pero_no_cuenta(
    admin_client, db_session, test_truck
):
    _puntos(db_session, [(0, LENTO), (10, 150.0), (20, LENTO)])

    (fila,) = _get(admin_client, "summary").json()
    assert fila["max_speed_kmh"] == 150
    assert fila["speeding"] == 0


def test_el_csv_del_resumen_no_cambia(admin_client, db_session, test_truck):
    _puntos(db_session, [*_rapidos(0, 10, 20), (30, 150.0), (40, LENTO)])
    assert _cuenta(admin_client) == {"TEST123": 1}

    filas = _filas_csv(_get(admin_client, "summary", format="csv"))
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
    assert len(filas) == 2 and len(filas[1]) == len(filas[0])
    assert filas[1][6] == "150,0"
