"""Viajes por fecha de salida (`GET /trips?from=&to=`) y horarios de cada parada."""

from datetime import UTC, datetime, timedelta

import pytest

from source.models.destination import Charger, Trip, TripStop
from source.models.truck import Truck

BASE = datetime(2026, 3, 5, 12, 0, tzinfo=UTC)
FUTURO = datetime(2099, 1, 1, tzinfo=UTC)
MINIMO = timedelta(microseconds=1)
HORA = timedelta(hours=1)

RANGO_INVERTIDO = "`from` no puede ser posterior a `to`"
FUERA_DE_RANGO = "Fecha fuera de rango"
# Válidas como ISO 8601, pero al llevarlas a UTC caen en el año 0 o en el 10000.
ANTES_DEL_ANIO_1 = "0001-01-01T00:00:00+14:00"
DESPUES_DEL_ANIO_9999 = "9999-12-31T23:59:59-14:00"


def _dador(db, org, nombre="Colchones Sur"):
    dador = Charger(organization_id=org.id, name=nombre)
    db.add(dador)
    db.commit()
    return dador


def _viaje(db, dador, salida, *, camion=None, paradas=()):
    viaje = Trip(
        organization_id=dador.organization_id,
        charger_id=dador.id,
        truck_id=camion.id if camion is not None else None,
        departure_at=salida,
        stops=list(paradas),
    )
    db.add(viaje)
    db.commit()
    return viaje.id


@pytest.fixture()
def dador(db_session, test_org):
    return _dador(db_session, test_org)


def _pedir(client, **params):
    """`desde` y `hasta` viajan como `from` y `to`; las fechas, en ISO 8601."""
    nombres = {"desde": "from", "hasta": "to"}
    return client.get(
        "/trips",
        params={
            nombres.get(k, k): v.isoformat() if isinstance(v, datetime) else v
            for k, v in params.items()
        },
    )


def _ids(client, **params):
    respuesta = _pedir(client, **params)
    assert respuesta.status_code == 200, respuesta.text
    return [v["id"] for v in respuesta.json()]


def _instante(texto):
    """SQLite devuelve las fechas sin zona: son UTC."""
    momento = datetime.fromisoformat(texto)
    return momento if momento.tzinfo else momento.replace(tzinfo=UTC)


# --- filtro -----------------------------------------------------------------


def test_los_dos_bordes_estan_incluidos(admin_client, db_session, dador):
    fin = BASE + HORA
    _viaje(db_session, dador, BASE - MINIMO)
    primero = _viaje(db_session, dador, BASE)
    ultimo = _viaje(db_session, dador, fin)
    _viaje(db_session, dador, fin + MINIMO)

    assert _ids(admin_client, desde=BASE, hasta=fin) == [ultimo, primero]


def test_solo_from_no_tiene_tope_superior(admin_client, db_session, dador):
    _viaje(db_session, dador, BASE - MINIMO)
    en_el_borde = _viaje(db_session, dador, BASE)
    futuro = _viaje(db_session, dador, FUTURO)

    assert _ids(admin_client, desde=BASE) == [futuro, en_el_borde]


def test_solo_to_no_tiene_tope_inferior(admin_client, db_session, dador):
    antiguo = _viaje(db_session, dador, datetime(2001, 1, 1, tzinfo=UTC))
    en_el_borde = _viaje(db_session, dador, BASE)
    _viaje(db_session, dador, BASE + MINIMO)

    assert _ids(admin_client, hasta=BASE) == [en_el_borde, antiguo]


def test_no_hay_rango_maximo(admin_client, db_session, dador):
    _viaje(db_session, dador, datetime(1999, 12, 31, tzinfo=UTC))
    antiguo = _viaje(db_session, dador, datetime(2001, 1, 1, tzinfo=UTC))
    futuro = _viaje(db_session, dador, FUTURO)

    desde = datetime(2000, 1, 1, tzinfo=UTC)
    assert _ids(admin_client, desde=desde, hasta=FUTURO) == [futuro, antiguo]


def test_sin_fechas_trae_todos_del_mas_nuevo_al_mas_viejo(admin_client, db_session, dador):
    antiguo = _viaje(db_session, dador, datetime(2001, 1, 1, tzinfo=UTC))
    futuro = _viaje(db_session, dador, FUTURO)
    medio = _viaje(db_session, dador, BASE)

    assert _ids(admin_client) == [futuro, medio, antiguo]


def test_una_fecha_sin_zona_es_utc(admin_client, db_session, dador):
    _viaje(db_session, dador, BASE - MINIMO)
    viaje = _viaje(db_session, dador, BASE)
    _viaje(db_session, dador, BASE + MINIMO)

    sin_zona = "2026-03-05T12:00:00"
    assert _ids(admin_client, desde=sin_zona, hasta=sin_zona) == [viaje]


@pytest.mark.parametrize("mismo_instante", ["2026-03-05T09:00:00-03:00", "2026-03-05T17:30:00+05:30"])
def test_una_fecha_con_otra_zona_vale_por_su_instante(
    admin_client, db_session, dador, mismo_instante
):
    _viaje(db_session, dador, BASE - MINIMO)
    viaje = _viaje(db_session, dador, BASE)
    _viaje(db_session, dador, BASE + MINIMO)

    # `from` y `to` iguales: es válido y trae lo que sale en ese instante.
    assert _ids(admin_client, desde=mismo_instante, hasta=mismo_instante) == [viaje]


def test_se_combina_con_dador_y_camion(admin_client, db_session, test_org, test_truck, dador):
    otro_dador = _dador(db_session, test_org, "Muebles Norte")
    otro_camion = Truck(id=2, plate="OTRO22", organization_id=test_org.id)
    db_session.add(otro_camion)
    db_session.commit()
    ambos = _viaje(db_session, dador, BASE, camion=test_truck)
    del_dador = _viaje(db_session, dador, BASE + HORA, camion=otro_camion)
    del_camion = _viaje(db_session, otro_dador, BASE + 2 * HORA, camion=test_truck)
    for fuera in (BASE - HORA, BASE + 3 * HORA):
        _viaje(db_session, dador, fuera, camion=test_truck)
    rango = {"desde": BASE, "hasta": BASE + 2 * HORA}

    assert _ids(admin_client, **rango) == [del_camion, del_dador, ambos]
    assert _ids(admin_client, **rango, charger_id=dador.id) == [del_dador, ambos]
    assert _ids(admin_client, **rango, truck_id=test_truck.id) == [del_camion, ambos]
    assert _ids(admin_client, **rango, charger_id=dador.id, truck_id=test_truck.id) == [ambos]


def test_el_orden_no_cambia_con_el_filtro(admin_client, db_session, dador):
    """Por salida, del más nuevo al más viejo; a igual salida, primero el último cargado."""
    medio = _viaje(db_session, dador, BASE + HORA)
    nuevo = _viaje(db_session, dador, BASE + 2 * HORA)
    viejo = _viaje(db_session, dador, BASE)
    medio_bis = _viaje(db_session, dador, BASE + HORA)
    _viaje(db_session, dador, BASE - HORA)

    assert _ids(admin_client, desde=BASE) == [nuevo, medio_bis, medio, viejo]


def test_el_filtro_no_muestra_viajes_de_otra_organizacion(
    admin_client, db_session, dador, test_org2
):
    dador_ajeno = _dador(db_session, test_org2, "Dador Ajeno")
    _viaje(db_session, dador_ajeno, BASE)
    propio = _viaje(db_session, dador, BASE)
    _viaje(db_session, dador, BASE - HORA)
    _viaje(db_session, dador, BASE + HORA)

    assert _ids(admin_client, desde=BASE, hasta=BASE) == [propio]
    assert _ids(admin_client, desde=BASE) == [propio + 2, propio]
    assert _ids(admin_client, hasta=BASE) == [propio, propio + 1]
    assert _ids(admin_client, desde=BASE, hasta=BASE, charger_id=dador_ajeno.id) == []


@pytest.mark.parametrize(
    ("desde", "hasta"),
    [
        ("2026-03-05T12:00:00.000001Z", "2026-03-05T12:00:00Z"),
        # A la vista `from` es anterior; como instante es una hora posterior.
        ("2026-03-05T10:00:00-03:00", "2026-03-05T12:00:00Z"),
        ("2026-03-05T10:00:00-03:00", "2026-03-05T12:00:00"),
    ],
)
def test_from_posterior_a_to_es_422(admin_client, dador, desde, hasta):
    respuesta = _pedir(admin_client, desde=desde, hasta=hasta)

    assert respuesta.status_code == 422
    assert respuesta.json()["detail"] == RANGO_INVERTIDO


def test_el_orden_del_rango_se_mira_por_instante(admin_client, db_session, dador):
    """`from` tiene la hora más alta a la vista, pero ocurre antes que `to`."""
    _viaje(db_session, dador, BASE - MINIMO)
    viaje = _viaje(db_session, dador, BASE)

    assert _ids(
        admin_client, desde="2026-03-05T12:00:00Z", hasta="2026-03-05T10:00:00-03:00"
    ) == [viaje]


@pytest.mark.parametrize(
    "params",
    [
        {"desde": ANTES_DEL_ANIO_1},
        {"desde": DESPUES_DEL_ANIO_9999},
        {"hasta": ANTES_DEL_ANIO_1},
        {"hasta": DESPUES_DEL_ANIO_9999},
        {"desde": ANTES_DEL_ANIO_1, "hasta": "2026-03-05T12:00:00Z"},
        {"desde": "2026-03-05T12:00:00Z", "hasta": DESPUES_DEL_ANIO_9999},
        {"desde": ANTES_DEL_ANIO_1, "hasta": DESPUES_DEL_ANIO_9999},
    ],
)
def test_una_fecha_que_no_entra_en_utc_es_422(admin_client, dador, params):
    respuesta = _pedir(admin_client, **params)

    assert respuesta.status_code == 422
    assert respuesta.json()["detail"] == FUERA_DE_RANGO


@pytest.mark.parametrize("zona", ["", "Z"])
def test_una_fecha_extrema_que_si_entra_en_utc_es_valida(admin_client, db_session, dador, zona):
    viaje = _viaje(db_session, dador, BASE)
    minima, maxima = f"0001-01-01T00:00:00{zona}", f"9999-12-31T23:59:59{zona}"

    assert _ids(admin_client, desde=minima, hasta=maxima) == [viaje]
    assert _ids(admin_client, desde=maxima) == []
    assert _ids(admin_client, hasta=minima) == []


@pytest.mark.parametrize("lado", ["desde", "hasta"])
def test_una_fecha_ilegible_es_422(admin_client, dador, lado):
    assert _pedir(admin_client, **{lado: "ayer"}).status_code == 422


# --- alta -------------------------------------------------------------------


def _alta(client, dador, salida):
    return client.post(
        "/trips",
        json={
            "charger_id": dador.id,
            "departure_at": salida,
            "stops": [{"address": "Av. Colón 1234", "lat": -31.41, "lng": -64.18}],
        },
    )


@pytest.mark.parametrize(
    "salida",
    [
        "2026-03-05T09:00:00-03:00",
        "2026-03-05T17:30:00+05:30",
        "2026-03-06T02:00:00+14:00",  # en su zona ya es el día siguiente
    ],
)
def test_el_alta_con_otra_zona_guarda_el_mismo_instante(admin_client, db_session, dador, salida):
    creado = _alta(admin_client, dador, salida)

    assert creado.status_code == 201, creado.text
    viaje_id = creado.json()["id"]
    assert _instante(creado.json()["departure_at"]) == BASE
    db_session.expire_all()
    guardada = db_session.get(Trip, viaje_id).departure_at
    assert guardada.replace(tzinfo=guardada.tzinfo or UTC) == BASE

    assert _ids(admin_client, desde=BASE, hasta=BASE) == [viaje_id]
    assert _ids(admin_client, desde=salida, hasta=salida) == [viaje_id]
    assert _ids(admin_client, desde=BASE + MINIMO) == []
    assert _ids(admin_client, hasta=BASE - MINIMO) == []


@pytest.mark.parametrize("salida", [ANTES_DEL_ANIO_1, DESPUES_DEL_ANIO_9999])
def test_el_alta_con_una_salida_que_no_entra_en_utc_es_422(
    admin_client, db_session, dador, salida
):
    assert _alta(admin_client, dador, salida).status_code == 422
    assert db_session.query(Trip).count() == 0


@pytest.mark.parametrize(
    ("salida", "estado"),
    [
        ("0001-01-01T00:00:00Z", 422),
        ("1999-12-31T23:59:59Z", 422),
        ("2000-01-01T00:00:00Z", 201),
        ("2100-12-31T23:59:59Z", 201),
        ("2101-01-01T00:00:00Z", 422),
        ("9999-12-31T23:59:59Z", 422),
    ],
)
def test_el_alta_rechaza_una_salida_de_un_anio_absurdo(
    admin_client, db_session, dador, salida, estado
):
    """Un viaje del año 1 no se puede pasar a hora local: rompía la lista entera del MCP."""
    assert _alta(admin_client, dador, salida).status_code == estado
    assert db_session.query(Trip).count() == (estado == 201)


# --- horarios de cada parada ------------------------------------------------

LLEGADA = BASE + timedelta(minutes=30)
PARTIDA = BASE + timedelta(minutes=42, seconds=20)


@pytest.fixture()
def con_horarios(db_session, dador):
    """Un viaje en curso: entregada, en el lugar y dos pendientes, una sin ubicar."""
    viaje_id = _viaje(
        db_session,
        dador,
        BASE,
        paradas=[
            TripStop(
                seq=1, address="Parada 1", lat=-31.4, lng=-64.1, status="delivered",
                arrived_at=LLEGADA, departed_at=PARTIDA,
            ),
            TripStop(
                seq=2, address="Parada 2", lat=-31.5, lng=-64.2, status="arrived",
                arrived_at=PARTIDA,
            ),
            TripStop(seq=3, address="Parada 3", lat=-31.6, lng=-64.3),
            TripStop(seq=4, address="Parada 4", needs_review=True),
        ],
    )
    viaje = db_session.get(Trip, viaje_id)
    viaje.status = "in_progress"
    db_session.commit()
    return viaje_id, [p.id for p in viaje.stops]


def _horarios(parada):
    """`(arrived_at, departed_at)`; las claves tienen que estar aunque sean null."""
    return tuple(
        _instante(parada[clave]) if parada[clave] is not None else None
        for clave in ("arrived_at", "departed_at")
    )


@pytest.mark.parametrize("respuesta", ["listado", "detalle", "agregar", "ordenar", "quitar"])
def test_las_respuestas_de_viaje_traen_los_horarios(admin_client, con_horarios, respuesta):
    viaje_id, (_, _, tercera, cuarta) = con_horarios
    ruta = f"/trips/{viaje_id}"
    nueva = {"address": "Parada nueva", "lat": -31.7, "lng": -64.4}
    r = {
        "listado": lambda: admin_client.get("/trips"),
        "detalle": lambda: admin_client.get(ruta),
        "agregar": lambda: admin_client.post(f"{ruta}/stops", json=nueva),
        "ordenar": lambda: admin_client.put(
            f"{ruta}/stops/order", json={"stop_ids": [cuarta, tercera]}
        ),
        "quitar": lambda: admin_client.delete(f"{ruta}/stops/{cuarta}"),
    }[respuesta]()

    assert r.status_code in (200, 201), r.text
    viaje = r.json()[0] if respuesta == "listado" else r.json()
    entregada, en_el_lugar, *pendientes = viaje["stops"]
    assert _horarios(entregada) == (LLEGADA, PARTIDA)
    assert _horarios(en_el_lugar) == (PARTIDA, None)
    assert pendientes
    assert all(_horarios(p) == (None, None) for p in pendientes)


def test_el_alta_y_el_reinicio_traen_los_horarios_en_null(admin_client, dador, con_horarios):
    viaje_id, _ = con_horarios
    alta = _alta(admin_client, dador, "2026-03-05T12:00:00Z")
    reinicio = admin_client.post(f"/trips/{viaje_id}/reset")

    assert (alta.status_code, reinicio.status_code) == (201, 200)
    paradas = alta.json()["stops"] + reinicio.json()["stops"]
    assert len(paradas) == 5
    assert all(_horarios(p) == (None, None) for p in paradas)


def test_la_cola_de_revision_y_ubicar_traen_los_horarios(admin_client, db_session, con_horarios):
    viaje_id, ids = con_horarios
    # Tal como están en la base, sin deducir nada del estado de la parada.
    db_session.get(TripStop, ids[3]).arrived_at = LLEGADA
    db_session.commit()

    (pendiente,) = admin_client.get("/destinations/pending").json()
    assert pendiente["id"] == ids[3]
    assert _horarios(pendiente) == (LLEGADA, None)

    ubicada = admin_client.patch(
        f"/trips/{viaje_id}/stops/{ids[3]}", json={"lat": -31.7, "lng": -64.4}
    )
    assert ubicada.status_code == 200, ubicada.text
    assert _horarios(ubicada.json()) == (LLEGADA, None)
