"""Editar un viaje: sumar, reordenar, quitar y ubicar paradas.

El geocoder y el ruteo se inyectan como dobles, así que nada sale a la red. SQLite
ignora `FOR UPDATE`: acá se verifica que el bloqueo se pida y que el estado se
lea después de pedirlo; la concurrencia real sólo se ve contra PostgreSQL.
"""

from datetime import UTC, datetime, timedelta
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


def _quitar(client, trip_id, stop_id):
    return client.delete(f"/trips/{trip_id}/stops/{stop_id}")


def _ubicar(client, trip_id, stop_id, coords=C):
    return client.patch(
        f"/trips/{trip_id}/stops/{stop_id}", json={"lat": coords[0], "lng": coords[1]}
    )


def _punto(db_session, truck, coords):
    advance_trip_progress(
        db_session,
        truck_id=truck.id,
        lat=coords[0],
        lng=coords[1],
        measured_at=datetime.now(UTC),
    )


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


# ---- Quitar paradas ----

SIN_UBICAR = (None, None)


def test_quitar_una_parada_devuelve_el_viaje_sin_huecos_en_la_numeracion(
    admin_client, db_session, test_org
):
    trip = _trip(
        db_session,
        test_org,
        status="in_progress",
        stops=(A, B, C, LEJOS, A),
        estados=("delivered", "arrived", "pending", "pending", "pending"),
    )
    trip_id = trip.id
    tercera = trip.stops[2].id

    response = _quitar(admin_client, trip_id, tercera)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == trip_id
    assert body["status"] == "in_progress"
    assert [(s["address"], s["seq"], s["status"]) for s in body["stops"]] == [
        ("Parada 1", 1, "delivered"),
        ("Parada 2", 2, "arrived"),
        ("Parada 4", 3, "pending"),
        ("Parada 5", 4, "pending"),
    ]
    assert len(_recorrido(db_session, trip_id)) == 4


def test_quitar_la_primera_corre_tambien_a_las_ya_entregadas(
    admin_client, db_session, test_org
):
    """Con una entregada después de la que se quita, tampoco queda el hueco."""
    trip = _trip(
        db_session,
        test_org,
        stops=(A, B, C),
        estados=("pending", "delivered", "pending"),
    )

    response = _quitar(admin_client, trip.id, trip.stops[0].id)

    assert [(s["address"], s["seq"]) for s in response.json()["stops"]] == [
        ("Parada 2", 1),
        ("Parada 3", 2),
    ]


def test_quitar_la_unica_parada_responde_409(admin_client, db_session, test_org):
    trip = _trip(db_session, test_org)

    response = _quitar(admin_client, trip.id, trip.stops[0].id)

    assert response.status_code == 409
    assert response.json()["detail"] == "Es la única parada del viaje; borrá el viaje"
    assert len(_recorrido(db_session, trip.id)) == 1


@pytest.mark.parametrize("estado", ["arrived", "delivered", "failed"])
def test_solo_se_quita_una_parada_pendiente(
    admin_client, db_session, test_org, estado
):
    trip = _trip(db_session, test_org, stops=(A, B), estados=(estado, "pending"))

    response = _quitar(admin_client, trip.id, trip.stops[0].id)

    assert response.status_code == 409
    assert response.json()["detail"] == "Sólo se puede quitar una parada pendiente"
    assert len(_recorrido(db_session, trip.id)) == 2


@pytest.mark.parametrize("estado", ["done", "cancelled"])
def test_de_un_viaje_cerrado_no_se_quitan_paradas(
    admin_client, db_session, test_org, estado
):
    trip = _trip(db_session, test_org, status=estado, stops=(A, B))

    response = _quitar(admin_client, trip.id, trip.stops[0].id)

    assert response.status_code == 409
    assert response.json()["detail"] == "El viaje ya no está abierto"
    assert len(_recorrido(db_session, trip.id)) == 2


def test_quitar_de_un_viaje_ajeno_o_una_parada_de_otro_viaje_responde_404(
    admin_client, db_session, test_org, test_org2
):
    ajeno = _trip(db_session, test_org2, stops=(A, B))
    propio = _trip(db_session, test_org, stops=(A, B))
    de_ajeno = ajeno.stops[0].id

    viaje_ajeno = _quitar(admin_client, ajeno.id, de_ajeno)
    parada_ajena = _quitar(admin_client, propio.id, de_ajeno)

    assert viaje_ajeno.status_code == 404
    assert viaje_ajeno.json()["detail"] == "Viaje no encontrado"
    assert parada_ajena.status_code == 404
    assert parada_ajena.json()["detail"] == "Destino no encontrado"
    assert _quitar(admin_client, 9999, de_ajeno).status_code == 404
    assert len(_recorrido(db_session, ajeno.id)) == 2
    assert len(_recorrido(db_session, propio.id)) == 2


def test_member_no_puede_quitar_ni_ubicar(client, db_session, test_org, test_user):
    trip = _trip(db_session, test_org, stops=(A, SIN_UBICAR))
    ubicada, sin_ubicar = [stop.id for stop in trip.stops]
    app.dependency_overrides[get_current_user] = lambda: test_user

    assert _quitar(client, trip.id, ubicada).status_code == 403
    assert _ubicar(client, trip.id, sin_ubicar).status_code == 403
    assert [stop.lat for stop in trip.stops] == [A[0], None]


def test_quitar_la_ultima_sin_ubicar_cierra_el_viaje_ya_entregado(
    admin_client, db_session, test_org
):
    trip = _trip(
        db_session,
        test_org,
        status="in_progress",
        stops=(A, SIN_UBICAR),
        estados=("delivered", "pending"),
    )

    response = _quitar(admin_client, trip.id, trip.stops[1].id)

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "done"


def test_quitar_no_cierra_un_viaje_que_todavia_no_empezo(
    admin_client, db_session, test_org
):
    trip = _trip(db_session, test_org, stops=(A, B), estados=("delivered", "pending"))

    response = _quitar(admin_client, trip.id, trip.stops[1].id)

    assert response.json()["status"] == "planned"


# ---- Ubicar paradas ----


def test_ubicar_una_parada_devuelve_solo_la_parada_y_la_telemetria_avanza_a_ella(
    admin_client, db_session, test_org, test_truck
):
    trip = _trip(
        db_session,
        test_org,
        truck=test_truck,
        status="in_progress",
        stops=(A, SIN_UBICAR),
        estados=("delivered", "pending"),
    )
    stop_id = trip.stops[1].id

    response = _ubicar(admin_client, trip.id, stop_id, B)

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["id"], body["lat"], body["lng"]) == (stop_id, *B)
    assert body["geo_source"] == "manual"
    assert body["needs_review"] is False
    for coords in (B, LEJOS):
        _punto(db_session, test_truck, coords)
    assert trip.status == "done"


def test_ubicar_una_anterior_no_deja_sin_cerrar_la_parada_donde_esta_el_camion(
    admin_client, db_session, test_org, test_truck
):
    trip = _trip(
        db_session,
        test_org,
        truck=test_truck,
        status="in_progress",
        stops=(SIN_UBICAR, B),
    )
    primera = trip.stops[0].id
    _punto(db_session, test_truck, B)
    db_session.commit()

    assert _ubicar(admin_client, trip.id, primera, A).status_code == 200
    _punto(db_session, test_truck, LEJOS)
    db_session.commit()

    assert [estado for *_, estado in _recorrido(db_session, trip.id)] == [
        "pending",
        "delivered",
    ]
    # Cerrada la que estaba en curso, la recién ubicada es la que toca.
    _punto(db_session, test_truck, A)
    assert [stop.status for stop in trip.stops] == ["arrived", "delivered"]


def test_una_parada_sin_ubicar_de_un_viaje_cancelado_se_puede_ubicar(
    admin_client, db_session, test_org
):
    """Sigue en la cola de revisión: ubicarla la saca y entrena la caché."""
    trip = _trip(db_session, test_org, status="cancelled", stops=(SIN_UBICAR,))

    response = _ubicar(admin_client, trip.id, trip.stops[0].id)

    assert response.status_code == 200, response.text
    assert db_session.query(AddressCache).one().provider == "manual"


def test_el_pin_de_una_pendiente_ya_ubicada_se_puede_corregir(
    admin_client, db_session, test_org
):
    trip = _trip(db_session, test_org)

    response = _ubicar(admin_client, trip.id, trip.stops[0].id, B)

    assert response.status_code == 200, response.text
    assert (response.json()["lat"], response.json()["lng"]) == B


@pytest.mark.parametrize(
    ("viaje", "parada", "detalle"),
    [
        ("in_progress", "arrived", "Sólo se puede ubicar una parada pendiente"),
        ("in_progress", "delivered", "Sólo se puede ubicar una parada pendiente"),
        ("done", "delivered", "El viaje ya no está abierto"),
        ("cancelled", "pending", "El viaje ya no está abierto"),
    ],
)
def test_el_pin_de_una_parada_ya_ubicada_no_reescribe_la_historia(
    admin_client, db_session, test_org, viaje, parada, detalle
):
    trip = _trip(db_session, test_org, status=viaje, estados=(parada,))

    response = _ubicar(admin_client, trip.id, trip.stops[0].id, B)

    assert response.status_code == 409
    assert response.json()["detail"] == detalle
    assert (trip.stops[0].lat, trip.stops[0].lng) == A
    assert db_session.query(AddressCache).count() == 0


def test_ubicar_en_un_viaje_ajeno_o_una_parada_de_otro_viaje_responde_404(
    admin_client, db_session, test_org, test_org2
):
    ajeno = _trip(db_session, test_org2, stops=(SIN_UBICAR,))
    propio = _trip(db_session, test_org)
    de_ajeno = ajeno.stops[0].id

    assert _ubicar(admin_client, ajeno.id, de_ajeno).status_code == 404
    assert _ubicar(admin_client, propio.id, de_ajeno).status_code == 404
    assert ajeno.stops[0].lat is None
    assert db_session.query(AddressCache).count() == 0


@pytest.mark.parametrize(
    "cuerpo",
    [
        '{"lat": NaN, "lng": 0}',
        '{"lat": 0, "lng": Infinity}',
        '{"lat": -Infinity, "lng": 0}',
        '{"lat": 1e999, "lng": 0}',
        '{"lat": "nan", "lng": 0}',
        '{"lat": NaN}',
    ],
)
def test_un_pin_que_no_es_un_numero_finito_responde_422(
    admin_client, db_session, test_org, cuerpo
):
    trip = _trip(db_session, test_org, stops=(SIN_UBICAR,))

    response = admin_client.patch(
        f"/trips/{trip.id}/stops/{trip.stops[0].id}",
        content=cuerpo,
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 422, response.text
    assert trip.stops[0].lat is None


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


def test_quitar_y_ubicar_bloquean_el_viaje(
    admin_client, db_session, test_org, bloqueos
):
    trip = _trip(db_session, test_org, stops=(A, SIN_UBICAR))
    ubicada, sin_ubicar = [stop.id for stop in trip.stops]

    assert _ubicar(admin_client, trip.id, sin_ubicar).status_code == 200
    assert len(bloqueos) == 1
    assert _quitar(admin_client, trip.id, ubicada).status_code == 200
    assert len(bloqueos) == 2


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

    for minuto, (lat, lng) in enumerate((A, LEJOS, C, LEJOS)):
        advance_trip_progress(
            db_session,
            truck_id=test_truck.id,
            lat=lat,
            lng=lng,
            measured_at=ahora + timedelta(minutes=minuto),
        )
    db_session.commit()

    assert [estado for *_, estado in _recorrido(db_session, trip.id)] == [
        "delivered",
        "pending",
        "delivered",
    ]
    # Sigue abierto: darla por entregada sería inventar la entrega.
    assert trip.status == "in_progress"
