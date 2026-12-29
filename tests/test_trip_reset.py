"""Reset de un viaje: la corrida nueva no hereda las paradas de la anterior."""

from datetime import UTC, datetime

import pytest

from source.main import app
from source.models.destination import Charger, Trip, TripStop
from source.services.auth import get_current_user


def _trip(db_session, org, *, truck=None, status="in_progress", dador="Colchones Sur"):
    charger = Charger(organization_id=org.id, name=dador)
    db_session.add(charger)
    db_session.flush()
    ahora = datetime.now(UTC)
    trip = Trip(
        organization_id=org.id,
        charger_id=charger.id,
        truck_id=truck.id if truck is not None else None,
        departure_at=ahora,
        status=status,
    )
    db_session.add(trip)
    db_session.flush()
    db_session.add_all(
        [
            TripStop(
                trip_id=trip.id,
                seq=1,
                address="Parada 1",
                lat=-31.42,
                lng=-64.18,
                status="delivered",
                arrived_at=ahora,
                departed_at=ahora,
            ),
            TripStop(
                trip_id=trip.id,
                seq=2,
                address="Parada 2",
                lat=-31.41,
                lng=-64.19,
                status="arrived",
                arrived_at=ahora,
            ),
        ]
    )
    db_session.commit()
    return trip


def test_reset_devuelve_el_viaje_a_planificado_con_todas_las_paradas_pendientes(
    admin_client, db_session, test_org, test_truck
):
    trip = _trip(db_session, test_org, truck=test_truck)

    response = admin_client.post(f"/trips/{trip.id}/reset")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "planned"
    assert [stop["status"] for stop in body["stops"]] == ["pending", "pending"]

    db_session.expire_all()
    paradas = (
        db_session.query(TripStop)
        .filter(TripStop.trip_id == trip.id)
        .order_by(TripStop.seq)
        .all()
    )
    assert [parada.status for parada in paradas] == ["pending", "pending"]
    assert all(parada.arrived_at is None for parada in paradas)
    assert all(parada.departed_at is None for parada in paradas)


def test_member_no_puede_resetear_un_viaje(client, test_user, db_session, test_org):
    app.dependency_overrides[get_current_user] = lambda: test_user
    trip = _trip(db_session, test_org)

    assert client.post(f"/trips/{trip.id}/reset").status_code == 403


def test_reset_de_un_viaje_ajeno_responde_404(admin_client, db_session, test_org2):
    ajeno = _trip(db_session, test_org2)

    assert admin_client.post(f"/trips/{ajeno.id}/reset").status_code == 404


def _estados(db_session, trip_id):
    db_session.expire_all()
    trip = db_session.get(Trip, trip_id)
    return trip.status, [stop.status for stop in trip.stops]


@pytest.mark.parametrize("cerrado", ["done", "cancelled"])
@pytest.mark.parametrize("abierto", ["planned", "in_progress"])
def test_reset_no_reabre_un_viaje_si_el_camion_tiene_otro_abierto(
    admin_client, db_session, test_org, test_truck, cerrado, abierto
):
    viejo = _trip(db_session, test_org, truck=test_truck, status=cerrado)
    actual = _trip(
        db_session, test_org, truck=test_truck, status=abierto, dador="Muebles Norte"
    )
    antes = _estados(db_session, viejo.id), _estados(db_session, actual.id)

    response = admin_client.post(f"/trips/{viejo.id}/reset")

    assert response.status_code == 409
    assert response.json()["detail"] == "El camión ya tiene otro viaje abierto"
    assert (_estados(db_session, viejo.id), _estados(db_session, actual.id)) == antes


def test_reset_reabre_un_viaje_terminado_si_el_camion_esta_libre(
    admin_client, db_session, test_org, test_truck
):
    """El simulador depende de esto para que la demo siga teniendo ruta."""
    trip = _trip(db_session, test_org, truck=test_truck, status="done")

    assert admin_client.post(f"/trips/{trip.id}/reset").status_code == 200
    assert _estados(db_session, trip.id) == ("planned", ["pending", "pending"])


def test_reset_de_un_viaje_sin_camion_no_mira_otros_viajes(
    admin_client, db_session, test_org, test_truck
):
    _trip(db_session, test_org, truck=test_truck)
    sin_camion = _trip(db_session, test_org, status="done", dador="Muebles Norte")

    assert admin_client.post(f"/trips/{sin_camion.id}/reset").status_code == 200
