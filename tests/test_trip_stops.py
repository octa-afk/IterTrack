"""Editar un viaje abierto: sumar paradas y cambiar el orden de las pendientes.

El geocoder y el ruteo se inyectan como dobles, así que nada sale a la red. SQLite
ignora `FOR UPDATE`: acá se verifica que el bloqueo se pida y que el estado se
lea después de pedirlo; la concurrencia real sólo se ve contra PostgreSQL.
"""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import event, update
from sqlalchemy.dialects import postgresql

from source.main import app
from source.models.destination import AddressCache, Charger, Trip, TripStop
from source.services import destinations
from source.services.auth import get_current_user
from source.services.devices import provision_device
from source.services.geocoding import GeoResult, get_geocoder, normalize_address
from source.services.routing import RouteResult, get_router
from source.services.trip_progress import advance_trip_progress

# Puntos del centro de Córdoba separados ~1,1 km: cada uno fuera del radio del otro.
A = (-31.4200, -64.1800)
B = (-31.4100, -64.1800)
C = (-31.4000, -64.1800)
LEJOS = (-31.4400, -64.1800)

PENDIENTES_CAMBIARON = (
    "Las paradas pendientes cambiaron; actualizá e intentá de nuevo"
)


class FakeGeocoder:
    name = "fake"

    def __init__(self, results=None, antes=None):
        self.results = results or {}
        self.calls: list[str] = []
        # Simula lo que pasa en la base mientras el proveedor responde.
        self.antes = antes

    def geocode(self, address):
        self.calls.append(address)
        if self.antes is not None:
            self.antes()
        coords = self.results.get(address)
        if coords is None:
            return None
        return GeoResult(lat=coords[0], lng=coords[1], provider=self.name, confidence=0.9)


class FakeRouter:
    name = "fake"

    def __init__(self):
        self.calls: list[list[tuple[float, float]]] = []

    def route(self, points):
        self.calls.append(points)
        return RouteResult(
            points=list(points), distance_m=1.0, duration_s=1.0, provider=self.name
        )


@pytest.fixture()
def usar_geocoder():
    def _install(results=None, antes=None):
        fake = FakeGeocoder(results, antes)
        app.dependency_overrides[get_geocoder] = lambda: fake
        return fake

    yield _install
    app.dependency_overrides.pop(get_geocoder, None)


@pytest.fixture()
def usar_router():
    def _install():
        fake = FakeRouter()
        app.dependency_overrides[get_router] = lambda: fake
        return fake

    yield _install
    app.dependency_overrides.pop(get_router, None)


def _trip(db_session, org, *, truck=None, status="planned", stops=(A,), estados=()):
    charger = Charger(organization_id=org.id, name=f"Dador {uuid4().hex[:6]}")
    db_session.add(charger)
    db_session.flush()
    trip = Trip(
        organization_id=org.id,
        charger_id=charger.id,
        truck_id=truck.id if truck is not None else None,
        departure_at=datetime.now(UTC),
        status=status,
    )
    db_session.add(trip)
    db_session.flush()
    for seq, (lat, lng) in enumerate(stops, start=1):
        db_session.add(
            TripStop(
                trip_id=trip.id,
                seq=seq,
                address=f"Parada {seq}",
                lat=lat,
                lng=lng,
                geo_source="provided",
                status=estados[seq - 1] if estados else "pending",
            )
        )
    db_session.commit()
    db_session.refresh(trip)
    return trip


def _nueva(address="Parada nueva", coords=C, **extra):
    cuerpo = {"address": address, **extra}
    if coords is not None:
        cuerpo["lat"], cuerpo["lng"] = coords
    return cuerpo


def _agregar(client, trip_id, **kwargs):
    return client.post(f"/trips/{trip_id}/stops", json=_nueva(**kwargs))


def _ordenar(client, trip_id, stop_ids):
    return client.put(f"/trips/{trip_id}/stops/order", json={"stop_ids": stop_ids})


def _recorrido(db_session, trip_id):
    """(dirección, seq, estado) tal como quedó en la base, en orden."""
    return [
        (stop.address, stop.seq, stop.status)
        for stop in db_session.query(TripStop)
        .filter(TripStop.trip_id == trip_id)
        .order_by(TripStop.seq)
        .populate_existing()
    ]


# ---- Agregar paradas ----


def test_las_paradas_se_agregan_al_final_y_en_secuencia(
    admin_client, db_session, test_org, test_truck
):
    trip = _trip(db_session, test_org, truck=test_truck, status="in_progress")

    primera = _agregar(admin_client, trip.id, address="Segunda", receiver="Kiosco")
    segunda = _agregar(admin_client, trip.id, address="Tercera")

    assert primera.status_code == 201, primera.text
    assert segunda.status_code == 201, segunda.text
    body = segunda.json()
    assert body["id"] == trip.id
    assert [(s["address"], s["seq"], s["status"]) for s in body["stops"]] == [
        ("Parada 1", 1, "pending"),
        ("Segunda", 2, "pending"),
        ("Tercera", 3, "pending"),
    ]
    agregada = body["stops"][1]
    assert agregada["receiver"] == "Kiosco"
    assert (agregada["lat"], agregada["lng"]) == C
    assert agregada["geo_source"] == "provided"
    assert agregada["needs_review"] is False
    # Sumar una parada no reemplaza ni cancela el viaje.
    assert body["status"] == "in_progress"
    assert db_session.query(Trip).count() == 1


def test_la_parada_agregada_va_despues_del_seq_maximo(
    admin_client, db_session, test_org
):
    trip = _trip(db_session, test_org, stops=(A, B))
    trip.stops[1].seq = 7
    db_session.commit()

    response = _agregar(admin_client, trip.id)

    assert [s["seq"] for s in response.json()["stops"]] == [1, 7, 8]


def test_agregar_sin_coordenada_usa_el_geocoder_y_puebla_la_cache(
    admin_client, db_session, test_org, usar_geocoder
):
    fake = usar_geocoder({"Av. Colón 1234": B})
    trip = _trip(db_session, test_org)

    response = _agregar(admin_client, trip.id, address="Av. Colón 1234", coords=None)

    assert response.status_code == 201, response.text
    stop = response.json()["stops"][-1]
    assert (stop["lat"], stop["lng"], stop["geo_source"]) == (*B, "fake")
    assert fake.calls == ["Av. Colón 1234"]
    assert db_session.query(AddressCache).one().provider == "fake"


def test_agregar_una_direccion_que_otro_pedido_acaba_de_guardar(
    admin_client, db_session, test_org, monkeypatch
):
    """Doble envío: la búsqueda no la ve, y al insertar la dirección ya está."""
    trip = _trip(db_session, test_org)
    db_session.add(
        AddressCache(
            organization_id=test_org.id,
            address_norm=normalize_address("Parada nueva"),
            address_raw="Parada nueva",
            lat=B[0],
            lng=B[1],
            provider="provided",
        )
    )
    db_session.commit()
    buscar = destinations._get_cached
    llamadas = []

    def _primera_vez_no_la_ve(*args):
        llamadas.append(args)
        return None if len(llamadas) == 1 else buscar(*args)

    monkeypatch.setattr(destinations, "_get_cached", _primera_vez_no_la_ve)

    response = _agregar(admin_client, trip.id)

    assert response.status_code == 201
    assert [stop["seq"] for stop in response.json()["stops"]] == [1, 2]
    guardada = db_session.query(AddressCache).populate_existing().one()
    assert (guardada.lat, guardada.lng) == C


def test_agregar_una_direccion_que_no_se_ubica_queda_para_revisar(
    admin_client, db_session, test_org, usar_geocoder
):
    usar_geocoder()
    trip = _trip(db_session, test_org)

    response = _agregar(admin_client, trip.id, address="Ruta 9 km 720", coords=None)

    assert response.status_code == 201, response.text
    stop = response.json()["stops"][-1]
    assert stop["lat"] is None and stop["lng"] is None
    assert stop["needs_review"] is True
    assert stop["status"] == "pending"


def test_agregar_a_un_viaje_ajeno_o_inexistente_responde_404(
    admin_client, db_session, test_org2
):
    ajeno = _trip(db_session, test_org2)

    assert _agregar(admin_client, ajeno.id).status_code == 404
    assert _agregar(admin_client, 9999).status_code == 404
    assert len(_recorrido(db_session, ajeno.id)) == 1


def test_member_no_puede_agregar_ni_reordenar(
    client, db_session, test_org, test_user
):
    trip = _trip(db_session, test_org, stops=(A, B))
    ids = [stop.id for stop in trip.stops]
    app.dependency_overrides[get_current_user] = lambda: test_user

    assert _agregar(client, trip.id).status_code == 403
    assert _ordenar(client, trip.id, ids[::-1]).status_code == 403
    assert [seq for _, seq, _ in _recorrido(db_session, trip.id)] == [1, 2]


@pytest.mark.parametrize("estado", ["done", "cancelled"])
def test_un_viaje_cerrado_no_se_edita(
    admin_client, db_session, test_org, usar_geocoder, estado
):
    fake = usar_geocoder({"Av. Colón 1234": B})
    trip = _trip(db_session, test_org, status=estado, stops=(A, B))
    ids = [stop.id for stop in trip.stops]

    agregado = _agregar(admin_client, trip.id, address="Av. Colón 1234", coords=None)
    ordenado = _ordenar(admin_client, trip.id, ids[::-1])

    for response in (agregado, ordenado):
        assert response.status_code == 409
        assert response.json()["detail"] == "El viaje ya no está abierto"
    # Por un viaje cerrado no se consulta al proveedor.
    assert fake.calls == []
    assert len(_recorrido(db_session, trip.id)) == 2


def test_un_viaje_que_se_cierra_mientras_se_geocodifica_no_admite_la_parada(
    admin_client, db_session, test_org, usar_geocoder
):
    """El estado se vuelve a mirar después de bloquear, no sólo al entrar."""
    trip = _trip(db_session, test_org, status="in_progress")
    trip_id = trip.id

    def cerrar():
        db_session.execute(
            update(Trip)
            .where(Trip.id == trip_id)
            .values(status="done")
            .execution_options(synchronize_session=False)
        )

    usar_geocoder({"Av. Colón 1234": B}, antes=cerrar)

    response = _agregar(admin_client, trip_id, address="Av. Colón 1234", coords=None)

    assert response.status_code == 409
    assert len(_recorrido(db_session, trip_id)) == 1


def test_el_tope_de_paradas_responde_409(admin_client, db_session, test_org):
    trip = _trip(db_session, test_org, stops=[A] * 199)

    assert _agregar(admin_client, trip.id).status_code == 201
    lleno = _agregar(admin_client, trip.id)

    assert lleno.status_code == 409
    assert "200" in lleno.json()["detail"]
    assert len(_recorrido(db_session, trip.id)) == 200


@pytest.mark.parametrize(
    "cuerpo",
    [
        {},
        {"address": "ab"},
        {"address": "Calle 1", "lat": -31.4},
        {"address": "Calle 1", "lat": -91, "lng": -64.1},
        {"address": "Calle 1", "receiver": "x" * 121},
    ],
)
def test_una_parada_invalida_responde_422(
    admin_client, db_session, test_org, cuerpo
):
    trip = _trip(db_session, test_org)

    response = admin_client.post(f"/trips/{trip.id}/stops", json=cuerpo)

    assert response.status_code == 422
    assert len(_recorrido(db_session, trip.id)) == 1


# ---- Reordenar ----


def test_reordenar_pendientes_deja_en_su_lugar_las_ya_alcanzadas(
    admin_client, db_session, test_org
):
    trip = _trip(
        db_session,
        test_org,
        status="in_progress",
        stops=(A, B, C, LEJOS, A),
        estados=("delivered", "arrived", "pending", "pending", "pending"),
    )
    p3, p4, p5 = [stop.id for stop in trip.stops][2:]

    response = _ordenar(admin_client, trip.id, [p5, p3, p4])

    assert response.status_code == 200, response.text
    assert [(s["address"], s["seq"]) for s in response.json()["stops"]] == [
        ("Parada 1", 1),
        ("Parada 2", 2),
        ("Parada 5", 3),
        ("Parada 3", 4),
        ("Parada 4", 5),
    ]
    assert [estado for *_, estado in _recorrido(db_session, trip.id)] == [
        "delivered",
        "arrived",
        "pending",
        "pending",
        "pending",
    ]


def test_reordenar_reparte_los_seq_que_ya_ocupaban_las_pendientes(
    admin_client, db_session, test_org
):
    """Con una entregada en el medio y huecos en la numeración, nada se corre."""
    trip = _trip(
        db_session,
        test_org,
        stops=(A, B, C),
        estados=("pending", "delivered", "pending"),
    )
    trip.stops[2].seq = 9
    db_session.commit()
    primera, _, tercera = [stop.id for stop in trip.stops]

    response = _ordenar(admin_client, trip.id, [tercera, primera])

    assert response.status_code == 200, response.text
    assert [(s["address"], s["seq"]) for s in response.json()["stops"]] == [
        ("Parada 3", 1),
        ("Parada 2", 2),
        ("Parada 1", 9),
    ]


@pytest.mark.parametrize("caso", ["falta", "sobra", "de_otro_viaje", "alcanzada"])
def test_reordenar_con_un_conjunto_que_no_coincide_responde_409(
    admin_client, db_session, test_org, caso
):
    trip = _trip(
        db_session,
        test_org,
        stops=(A, B, C),
        estados=("delivered", "pending", "pending"),
    )
    otro = _trip(db_session, test_org)
    entregada, p2, p3 = [stop.id for stop in trip.stops]
    stop_ids = {
        "falta": [p3],
        "sobra": [p3, p2, 9999],
        "de_otro_viaje": [p3, otro.stops[0].id],
        "alcanzada": [p3, p2, entregada],
    }[caso]
    antes = _recorrido(db_session, trip.id)

    response = _ordenar(admin_client, trip.id, stop_ids)

    assert response.status_code == 409
    assert response.json()["detail"] == PENDIENTES_CAMBIARON
    assert _recorrido(db_session, trip.id) == antes


@pytest.mark.parametrize(
    "cuerpo",
    [
        {},
        {"stop_ids": []},
        {"stop_ids": [1, 1]},
        {"stop_ids": list(range(1, 202))},
        {"stop_ids": ["uno"]},
        {"stop_ids": [1], "force": True},
    ],
)
def test_un_orden_invalido_responde_422(admin_client, db_session, test_org, cuerpo):
    trip = _trip(db_session, test_org)

    response = admin_client.put(f"/trips/{trip.id}/stops/order", json=cuerpo)

    assert response.status_code == 422


def test_reordenar_un_viaje_ajeno_o_inexistente_responde_404(
    admin_client, db_session, test_org2
):
    ajeno = _trip(db_session, test_org2, stops=(A, B))
    ids = [stop.id for stop in ajeno.stops]

    assert _ordenar(admin_client, ajeno.id, ids[::-1]).status_code == 404
    assert _ordenar(admin_client, 9999, ids).status_code == 404
    assert [seq for _, seq, _ in _recorrido(db_session, ajeno.id)] == [1, 2]


# ---- Bloqueo ----


@pytest.fixture()
def bloqueos(db_session):
    """SELECT sobre `trips` que piden `FOR UPDATE`, compilados como en PostgreSQL."""
    pedidos: list[str] = []

    def anotar(state):
        if state.is_select:
            sql = str(state.statement.compile(dialect=postgresql.dialect()))
            if "FOR UPDATE" in sql and "FROM trips" in sql:
                pedidos.append(sql)

    event.listen(db_session, "do_orm_execute", anotar)
    yield pedidos
    event.remove(db_session, "do_orm_execute", anotar)


def test_agregar_reordenar_y_la_telemetria_bloquean_el_viaje(
    admin_client, db_session, test_org, test_truck, bloqueos
):
    trip = _trip(db_session, test_org, truck=test_truck, stops=(A, B))
    ids = [stop.id for stop in trip.stops]

    _agregar(admin_client, trip.id)
    assert len(bloqueos) == 1
    _ordenar(admin_client, trip.id, [ids[1], ids[0], ids[1] + 1])
    assert len(bloqueos) == 2
    advance_trip_progress(
        db_session,
        truck_id=test_truck.id,
        lat=LEJOS[0],
        lng=LEJOS[1],
        measured_at=datetime.now(UTC),
    )
    assert len(bloqueos) == 3


def test_el_progreso_no_decide_con_paradas_que_la_sesion_tenia_cargadas(
    db_session, test_org, test_truck
):
    """Una parada sumada por otro después de cargar el viaje mantiene el viaje abierto."""
    trip = _trip(db_session, test_org, truck=test_truck, status="in_progress", stops=(A,))
    assert len(trip.stops) == 1
    db_session.add(TripStop(trip_id=trip.id, seq=2, address="Nueva", lat=B[0], lng=B[1]))
    db_session.flush()

    for punto in (A, LEJOS):
        advance_trip_progress(
            db_session,
            truck_id=test_truck.id,
            lat=punto[0],
            lng=punto[1],
            measured_at=datetime.now(UTC),
        )

    assert trip.status == "in_progress"
    assert [stop.status for stop in trip.stops] == ["delivered", "pending"]


# ---- De punta a punta: ruta e ingesta ----


def test_la_ruta_y_la_telemetria_siguen_el_orden_nuevo(
    admin_client, db_session, test_org, test_truck, usar_router
):
    router = usar_router()
    trip = _trip(db_session, test_org, truck=test_truck, stops=(A, B))
    trip_id = trip.id
    a_id, b_id = [stop.id for stop in trip.stops]
    token = provision_device(db_session, "PARADAS-01", test_truck.id)
    secuencia = iter(range(1, 100))

    def reportar(punto):
        response = admin_client.post(
            "/devices/ingest",
            json={
                "batch_id": str(uuid4()),
                "points": [
                    {
                        "sequence": next(secuencia),
                        "lat": punto[0],
                        "long": punto[1],
                        "speed": 20,
                        "heading": 90,
                        "recorded_at": datetime.now(UTC).isoformat(),
                    }
                ],
            },
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.json()["results"][0]["status"] == "accepted"

    def destino():
        response = admin_client.get(f"/trips/{trip_id}/route")
        assert response.status_code == 200, response.text
        return response.json()["stop_id"], router.calls[-1][-1]

    def estado():
        body = admin_client.get(f"/trips/{trip_id}").json()
        return body["status"], [(s["id"], s["status"]) for s in body["stops"]]

    reportar(LEJOS)
    assert destino() == (a_id, A)

    c_id = _agregar(admin_client, trip_id).json()["stops"][-1]["id"]
    assert destino() == (a_id, A)

    assert _ordenar(admin_client, trip_id, [c_id, a_id, b_id]).status_code == 200
    assert destino() == (c_id, C)

    # La que era primera ya no es la que toca: pasar por ahí no la marca.
    reportar(A)
    assert estado()[1] == [(c_id, "pending"), (a_id, "pending"), (b_id, "pending")]

    for punto in (C, LEJOS, A, LEJOS):
        reportar(punto)
    assert estado() == (
        "in_progress",
        [(c_id, "delivered"), (a_id, "delivered"), (b_id, "pending")],
    )
    assert destino() == (b_id, B)

    # Sumada con el viaje en curso: entregar la que era última ya no lo cierra.
    d = (-31.3900, -64.1800)
    d_id = _agregar(admin_client, trip_id, coords=d).json()["stops"][-1]["id"]
    reportar(B)
    reportar(LEJOS)
    assert estado()[0] == "in_progress"
    assert destino() == (d_id, d)

    reportar(d)
    reportar(LEJOS)
    assert estado()[0] == "done"


def test_una_parada_sin_ubicar_no_frena_a_las_siguientes(
    db_session, test_org, test_truck
):
    trip = _trip(db_session, test_org, truck=test_truck, stops=(A, (None, None), C))
    ahora = datetime.now(UTC)

    for lat, lng in (A, LEJOS, C, LEJOS):
        advance_trip_progress(
            db_session, truck_id=test_truck.id, lat=lat, lng=lng, measured_at=ahora
        )
    db_session.commit()

    assert [estado for *_, estado in _recorrido(db_session, trip.id)] == [
        "delivered",
        "pending",
        "delivered",
    ]
    # Sigue abierto: darla por entregada sería inventar la entrega.
    assert trip.status == "in_progress"
