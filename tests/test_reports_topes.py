"""Topes de puntos de los reportes: por camión, por la suma y sin cargar de más."""

import gc
import tracemalloc
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event, insert

import source.services.reports as reports
from source.models.truck import TrackingPoint, Truck

# Un período fijo y pasado: ningún resultado depende del reloj.
DESDE = datetime(2026, 3, 5, 12, 0, tzinfo=UTC)
HASTA = DESDE + timedelta(hours=1)
ENDPOINTS = ("drives", "stops", "summary", "speeding")
cada_reporte = pytest.mark.parametrize("path", ENDPOINTS)


def _camion(db, organizacion, camion_id, patente, puntos=0, **datos):
    db.add(Truck(id=camion_id, plate=patente, organization_id=organizacion.id, **datos))
    db.commit()
    _puntos(db, camion_id, [DESDE + timedelta(seconds=10 * i) for i in range(puntos)])


def _puntos(db, camion_id, momentos):
    """Inserta sin pasar por el ORM: así la sesión no guarda instancias de los puntos."""
    filas = [
        {
            "truck_id": camion_id,
            "lat": -31.4 + 0.001 * (i % 100),
            "long": -64.18,
            "speed": 40.0,
            "heading": 90.0,
            "recorded_at": momento,
        }
        for i, momento in enumerate(momentos)
    ]
    if filas:
        db.execute(insert(TrackingPoint), filas)
    db.commit()


def _get(client, path, **params):
    periodo = {"from": DESDE.isoformat(), "to": HASTA.isoformat()}
    return client.get(f"/reports/{path}", params={**periodo, **params})


def _rechazo(respuesta) -> str:
    assert respuesta.status_code == 422, respuesta.text
    detalle = respuesta.json()["detail"]
    assert "acotá" in detalle
    return detalle


@pytest.fixture()
def topes(monkeypatch):
    def fijar(por_camion, total):
        # `raising=False`: que las constantes existan lo verifica su propio test.
        monkeypatch.setattr(reports, "MAX_POINTS", por_camion, raising=False)
        monkeypatch.setattr(reports, "MAX_POINTS_TOTAL", total, raising=False)

    return fijar


def test_valores_de_los_topes():
    assert reports.MAX_POINTS == 300_000
    assert reports.MAX_POINTS_TOTAL == 1_000_000


# --- tope por camión --------------------------------------------------------


@cada_reporte
def test_justo_en_el_tope_por_camion_se_acepta(admin_client, db_session, test_org, topes, path):
    _camion(db_session, test_org, 1, "AAA111", puntos=6)
    topes(6, 100)

    respuesta = _get(admin_client, path)
    assert respuesta.status_code == 200
    if path == "summary":
        assert respuesta.json()[0]["points"] == 6  # completo, sin truncar


@cada_reporte
@pytest.mark.parametrize("formato", ["json", "csv"])
def test_uno_mas_que_el_tope_por_camion_se_rechaza(
    admin_client, db_session, test_org, topes, path, formato
):
    _camion(db_session, test_org, 1, "AAA111", puntos=2)
    _camion(db_session, test_org, 2, "BBB222", puntos=7)
    topes(6, 100)

    assert "BBB222" in _rechazo(_get(admin_client, path, format=formato))


@cada_reporte
def test_el_tope_por_camion_no_mira_la_suma(admin_client, db_session, test_org, topes, path):
    for i, patente in enumerate(("AAA111", "BBB222", "CCC333"), start=1):
        _camion(db_session, test_org, i, patente, puntos=6)
    topes(6, 100)

    assert _get(admin_client, path).status_code == 200


def test_si_varios_superan_nombra_a_alguno(admin_client, db_session, test_org, topes):
    _camion(db_session, test_org, 1, "AAA111", puntos=7)
    _camion(db_session, test_org, 2, "BBB222", puntos=8)
    topes(6, 100)

    detalle = _rechazo(_get(admin_client, "summary"))
    assert "AAA111" in detalle or "BBB222" in detalle


# --- tope de la suma --------------------------------------------------------


@cada_reporte
def test_justo_en_el_tope_total_se_acepta(admin_client, db_session, test_org, topes, path):
    _camion(db_session, test_org, 1, "AAA111", puntos=5)
    _camion(db_session, test_org, 2, "BBB222", puntos=5)
    topes(6, 10)

    respuesta = _get(admin_client, path)
    assert respuesta.status_code == 200
    if path == "summary":
        assert [f["points"] for f in respuesta.json()] == [5, 5]


@cada_reporte
@pytest.mark.parametrize("formato", ["json", "csv"])
def test_uno_mas_que_el_tope_total_se_rechaza(
    admin_client, db_session, test_org, topes, path, formato
):
    _camion(db_session, test_org, 1, "AAA111", puntos=5)
    _camion(db_session, test_org, 2, "BBB222", puntos=6)
    topes(6, 10)

    assert "elegí un camión" in _rechazo(_get(admin_client, path, format=formato))


@cada_reporte
def test_el_tope_por_camion_se_evalua_antes_que_la_suma(
    admin_client, db_session, test_org, topes, path
):
    _camion(db_session, test_org, 1, "AAA111", puntos=5)
    _camion(db_session, test_org, 2, "BBB222", puntos=7)
    topes(6, 10)  # se superan los dos

    assert "BBB222" in _rechazo(_get(admin_client, path))


# --- un solo camión ---------------------------------------------------------


@cada_reporte
def test_por_camion_funciona_lo_que_la_flota_rechaza(
    admin_client, db_session, test_org, topes, path
):
    _camion(db_session, test_org, 1, "AAA111", puntos=6)
    _camion(db_session, test_org, 2, "BBB222", puntos=6)
    topes(6, 10)

    assert "elegí un camión" in _rechazo(_get(admin_client, path))
    for camion_id in (1, 2):
        assert _get(admin_client, path, truck_id=camion_id).status_code == 200


@cada_reporte
def test_con_truck_id_solo_cuenta_ese_camion(admin_client, db_session, test_org, topes, path):
    _camion(db_session, test_org, 1, "AAA111", puntos=6)
    _camion(db_session, test_org, 2, "BBB222", puntos=7)
    topes(6, 100)

    assert _get(admin_client, path, truck_id=1).status_code == 200
    assert "BBB222" in _rechazo(_get(admin_client, path, truck_id=2))


# --- qué puntos cuentan -----------------------------------------------------


@cada_reporte
@pytest.mark.parametrize("por_camion, total", [(6, 100), (50, 10)])
def test_los_puntos_ajenos_no_cuentan(
    admin_client, db_session, test_org, test_org2, topes, path, por_camion, total
):
    _camion(db_session, test_org, 1, "AAA111", puntos=5)
    _camion(db_session, test_org2, 2, "AJENO1", puntos=20)
    topes(por_camion, total)

    assert _get(admin_client, path).status_code == 200


@cada_reporte
def test_el_rechazo_no_nombra_camiones_ajenos(
    admin_client, db_session, test_org, test_org2, topes, path
):
    _camion(db_session, test_org2, 1, "AJENO1", puntos=20)
    _camion(db_session, test_org, 2, "BBB222", puntos=7)
    topes(6, 100)

    detalle = _rechazo(_get(admin_client, path))
    assert "BBB222" in detalle and "AJENO1" not in detalle


@cada_reporte
def test_un_camion_ajeno_sigue_siendo_404(
    admin_client, db_session, test_org, test_org2, topes, path
):
    _camion(db_session, test_org2, 2, "AJENO1", puntos=20)
    topes(6, 10)

    respuesta = _get(admin_client, path, truck_id=2)
    assert respuesta.status_code == 404 and "AJENO1" not in respuesta.text


def test_platform_admin_cuenta_todas_las_organizaciones(
    platform_client, db_session, test_org, test_org2, topes
):
    _camion(db_session, test_org, 1, "AAA111", puntos=6)
    _camion(db_session, test_org2, 2, "BBB222", puntos=6)

    topes(6, 12)
    assert _get(platform_client, "summary").status_code == 200
    topes(6, 11)
    assert "elegí un camión" in _rechazo(_get(platform_client, "summary"))
    topes(5, 100)
    _rechazo(_get(platform_client, "summary"))


@cada_reporte
def test_lo_anterior_a_la_transferencia_no_cuenta(
    admin_client, db_session, test_org, topes, path
):
    """Esos puntos son de la empresa anterior: el usuario no los ve."""
    desde = DESDE + timedelta(seconds=40)
    _camion(db_session, test_org, 1, "AAA111", puntos=10, organization_since=desde)  # ve 6

    topes(6, 6)
    assert _get(admin_client, path).status_code == 200
    topes(5, 100)
    assert "AAA111" in _rechazo(_get(admin_client, path))


@cada_reporte
def test_solo_cuentan_los_puntos_del_periodo(admin_client, db_session, test_org, topes, path):
    _camion(db_session, test_org, 1, "AAA111")
    segundo = timedelta(seconds=1)
    fuera = [DESDE - i * segundo for i in (1, 2, 3)] + [HASTA + i * segundo for i in (1, 2, 3)]
    # Los dos extremos están adentro.
    _puntos(db_session, 1, [*fuera, DESDE, DESDE + timedelta(minutes=30), HASTA])

    topes(3, 3)
    assert _get(admin_client, path).status_code == 200
    topes(2, 100)
    assert "AAA111" in _rechazo(_get(admin_client, path))
    topes(3, 2)
    assert "elegí un camión" in _rechazo(_get(admin_client, path))


@cada_reporte
def test_sin_camiones_no_hay_rechazo(admin_client, topes, path):
    topes(0, 0)
    respuesta = _get(admin_client, path)
    assert respuesta.status_code == 200 and respuesta.json() == []


# --- carga en memoria -------------------------------------------------------


@contextmanager
def _espiar(db):
    """Lecturas de coordenadas de `tracking_points` e instancias ORM de puntos creadas."""
    lecturas, instancias = [], []

    def consulta(_conn, _cursor, sentencia, *_resto):
        # Un `count(*)` sobre una subconsulta nombra las columnas, pero no trae puntos.
        texto = sentencia.lower()
        if "tracking_points" in texto and "lat" in texto and "count(" not in texto:
            lecturas.append(sentencia)

    def instancia(objeto, _contexto):
        instancias.append(type(objeto).__name__)

    motor = db.get_bind()
    event.listen(motor, "before_cursor_execute", consulta)
    event.listen(TrackingPoint, "load", instancia)
    try:
        yield lecturas, instancias
    finally:
        event.remove(motor, "before_cursor_execute", consulta)
        event.remove(TrackingPoint, "load", instancia)


@cada_reporte
@pytest.mark.parametrize("por_camion, total", [(6, 100), (7, 10)])
def test_el_rechazo_no_carga_ningun_punto(
    admin_client, db_session, test_org, topes, path, por_camion, total
):
    # El que supera es el último: el primero tampoco se tiene que haber cargado.
    _camion(db_session, test_org, 1, "AAA111", puntos=5)
    _camion(db_session, test_org, 2, "BBB222", puntos=7)
    topes(por_camion, total)

    with _espiar(db_session) as (lecturas, instancias):
        _rechazo(_get(admin_client, path))
    assert lecturas == [] and instancias == []


@cada_reporte
def test_un_reporte_aceptado_no_crea_objetos_orm(admin_client, db_session, test_org, path):
    _camion(db_session, test_org, 1, "AAA111", puntos=5)
    _camion(db_session, test_org, 2, "BBB222", puntos=5)

    with _espiar(db_session) as (lecturas, instancias):
        assert _get(admin_client, path).status_code == 200
    assert lecturas  # el espía ve la carga: el test de rechazo no pasa en falso
    assert instancias == []


def _pico(client, path, **params) -> int:
    gc.collect()
    tracemalloc.start()
    try:
        assert _get(client, path, **params).status_code == 200
        return tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


@cada_reporte
def test_la_memoria_no_crece_con_la_flota(admin_client, db_session, test_org, path):
    """Los puntos de un camión se descartan antes del siguiente: 8 no cuestan 8 veces uno."""
    momentos = [DESDE + timedelta(seconds=i) for i in range(3000)]
    for i in range(1, 9):
        _camion(db_session, test_org, i, f"TR{i}")
        _puntos(db_session, i, momentos)
    _get(admin_client, path)  # calienta las cachés de SQLAlchemy y FastAPI

    uno = _pico(admin_client, path, truck_id=1)
    flota = _pico(admin_client, path)
    assert flota < 3 * uno  # holgado: todo junto da cerca de 8


# --- lo que no cambia -------------------------------------------------------


@pytest.mark.parametrize("path", ["positions", "logs"])
@pytest.mark.parametrize("formato", ["json", "csv"])
def test_posiciones_y_registros_no_usan_los_topes(
    admin_client, db_session, test_org, topes, path, formato
):
    _camion(db_session, test_org, 1, "AAA111", puntos=5)
    topes(0, 0)

    respuesta = _get(admin_client, path, format=formato)
    assert respuesta.status_code == 200
    if path == "positions" and formato == "json":
        cuerpo = respuesta.json()
        assert len(cuerpo["items"]) == 5 and cuerpo["truncated"] is False


def test_el_orden_de_los_reportes_no_cambia(admin_client, db_session, test_org):
    """Resumen por patente; recorridos y detenciones del más nuevo al más viejo, entre camiones."""
    inicios = {1: ("CCC333", 0), 2: ("AAA111", 20), 3: ("BBB222", 10)}
    for camion_id, (patente, minuto) in inicios.items():
        _camion(db_session, test_org, camion_id, patente)
        comienzo = DESDE + timedelta(minutes=minuto)
        andando = [comienzo + timedelta(seconds=10 * i) for i in range(5)]
        _puntos(db_session, camion_id, andando)
        db_session.execute(
            insert(TrackingPoint),
            [
                {
                    "truck_id": camion_id,
                    "lat": -31.39,
                    "long": -64.18,
                    "speed": 0.0,
                    "heading": 90.0,
                    "recorded_at": comienzo + timedelta(minutes=1 + i),
                }
                for i in range(4)
            ],
        )
        db_session.commit()

    resumen = _get(admin_client, "summary").json()
    assert [f["plate"] for f in resumen] == ["AAA111", "BBB222", "CCC333"]
    for path, duracion in (("drives", 40), ("stops", 180)):
        filas = _get(admin_client, path).json()
        assert [f["plate"] for f in filas] == ["AAA111", "BBB222", "CCC333"], path
        assert [f["duration_s"] for f in filas] == [duracion] * 3, path
