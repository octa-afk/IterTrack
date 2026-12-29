"""Geocercas: detección, alertas y API. Los C1 a C23 son de `odd/tasks/geocercas.md`."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

from source.main import app
from source.models.device import Device, DeviceAssignment
from source.models.geofence import Geofence, GeofenceEvent, GeofenceState, GeofenceTruck
from source.models.truck import TrackingPoint, Truck
from source.models.user import User
from source.services import geofence_detection
from source.services.auth import get_current_user
from source.services.devices import ingest_points, provision_device

CENTER = (-31.4200, -64.1800)
CORDOBA = ZoneInfo("America/Argentina/Cordoba")
M_PER_DEGREE = 111_194.93
YESTERDAY = datetime.now(CORDOBA).date() - timedelta(days=1)


def local(clock: str) -> datetime:
    """Una hora de ayer en Córdoba: la ingesta no acepta puntos del futuro."""
    return datetime.combine(YESTERDAY, datetime.strptime(clock, "%H:%M:%S").time(), CORDOBA)


def point(meters: float, when: datetime, sequence: int) -> dict:
    """Un punto a `meters` al norte del centro."""
    return {
        "sequence": sequence,
        "lat": CENTER[0] + meters / M_PER_DEGREE,
        "long": CENTER[1],
        "speed": 30,
        "heading": 0,
        "recorded_at": when.astimezone(UTC).isoformat(),
    }


@pytest.fixture()
def fence(db_session, test_org):
    zone = Geofence(
        organization_id=test_org.id,
        name="Base",
        lat=CENTER[0],
        lng=CENTER[1],
        radius_m=200,
        alert_from=datetime.strptime("22:00", "%H:%M").time(),
        alert_to=datetime.strptime("06:00", "%H:%M").time(),
    )
    db_session.add(zone)
    db_session.commit()
    return zone


@pytest.fixture()
def drive(db_session, test_truck):
    """Manda un lote por la ingesta real: distancias al centro cada 10 s desde `start`."""
    provision_device(db_session, "AA:BB:CC:DD:EE:01", test_truck.id)
    device = db_session.query(Device).one()
    # La asignación tiene que cubrir los puntos de ayer.
    db_session.query(DeviceAssignment).one().valid_from = datetime.now(UTC) - timedelta(days=5)
    db_session.commit()

    def _drive(start: datetime, *meters: float, batch=None) -> list[dict]:
        points = [
            point(m, start + timedelta(seconds=10 * i), i) for i, m in enumerate(meters)
        ]
        results = ingest_points(db_session, device, batch or uuid4(), points)
        db_session.commit()
        return results

    return _drive


def events(db_session) -> list[GeofenceEvent]:
    return db_session.query(GeofenceEvent).order_by(GeofenceEvent.id).all()


def utc(moment: datetime) -> datetime:
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


def state(db_session) -> GeofenceState:
    return db_session.query(GeofenceState).one()


# --- Detección ----------------------------------------------------------------


@pytest.mark.parametrize(("meters", "inside"), [(0, True), (900, False)])
def test_c1_c2_el_primer_punto_solo_fija_el_estado(db_session, fence, drive, meters, inside):
    drive(local("12:00:00"), meters)

    assert state(db_session).inside is inside
    assert events(db_session) == []


def test_c3_salida_de_noche_es_alerta_con_la_hora_del_primer_punto(db_session, fence, drive):
    drive(local("22:59:50"), 0, 300, 500)

    [event] = events(db_session)
    assert (event.kind, event.is_alert) == ("exit", True)
    assert utc(event.occurred_at) == local("23:00:00")
    assert event.lat == pytest.approx(CENTER[0] + 300 / M_PER_DEGREE)
    assert state(db_session).inside is False


@pytest.mark.parametrize(
    ("clock", "is_alert"),
    [
        ("10:00:00", False),  # C4
        ("02:00:00", True),  # C5: el horario cruza la medianoche
        ("21:59:59", False),
        ("22:00:00", True),  # C6: desde es inclusivo
        ("05:59:59", True),
        ("06:00:00", False),  # C6: hasta es exclusivo
    ],
)
def test_c4_c5_c6_la_alerta_depende_del_horario(db_session, fence, drive, clock, is_alert):
    drive(local(clock) - timedelta(seconds=10), 0, 300, 500)

    [event] = events(db_session)
    assert event.is_alert is is_alert


def test_un_horario_dentro_del_mismo_dia(db_session, fence, drive):
    fence.alert_from = datetime.strptime("08:00", "%H:%M").time()
    fence.alert_to = datetime.strptime("18:00", "%H:%M").time()
    db_session.commit()

    drive(local("12:00:00"), 0, 300, 500)
    drive(local("20:00:00"), 0, 0, 300, 500)

    assert [e.is_alert for e in events(db_session) if e.kind == "exit"] == [True, False]


def test_sin_horario_se_alerta_todo_el_dia(db_session, fence, drive):
    fence.alert_from = fence.alert_to = None
    db_session.commit()

    drive(local("12:00:00"), 0, 300, 500)

    assert events(db_session)[0].is_alert is True


def test_c7_un_salto_del_gps_no_es_una_salida(db_session, fence, drive):
    drive(local("23:00:00"), 0, 900, 0, 900, 0)

    assert events(db_session) == []
    assert state(db_session).pending_since is None


def test_c8_estacionado_en_el_borde_no_genera_eventos(db_session, fence, drive):
    drive(local("23:00:00"), 190, *([240, 205, 190, 235, 240] * 10))

    assert events(db_session) == []


def test_c9_la_entrada_se_guarda_y_alerta_solo_si_se_pide(db_session, fence, drive):
    drive(local("23:00:00"), 900, 150, 150)
    fence.alert_on_enter = True
    db_session.commit()
    drive(local("23:10:00"), 500, 500, 100, 100)

    assert [(e.kind, e.is_alert) for e in events(db_session)] == [
        ("enter", False),
        ("exit", True),
        ("enter", True),
    ]


def test_c10_un_lote_repetido_no_duplica_eventos(db_session, fence, drive):
    batch = uuid4()
    drive(local("23:00:00"), 0, 300, 500, batch=batch)
    results = drive(local("23:00:00"), 0, 300, 500, batch=batch)

    assert all(r["replayed"] for r in results)
    assert len(events(db_session)) == 1


def test_c11_una_salida_informada_tarde_sigue_siendo_alerta(db_session, fence, drive):
    drive(local("02:00:00"), 0)
    before = datetime.now(UTC)
    drive(local("02:10:00"), 300, 500, 900)

    [event] = events(db_session)
    assert event.is_alert is True
    assert utc(event.occurred_at) == local("02:10:00")
    assert utc(event.detected_at) >= before


def test_c12_un_punto_atrasado_se_guarda_pero_no_mueve_el_estado(db_session, fence, drive):
    drive(local("03:00:00"), 0)
    drive(local("02:00:00"), 900, 900)

    assert db_session.query(TrackingPoint).count() == 3
    assert state(db_session).inside is True
    assert events(db_session) == []


def test_c13_estar_afuera_dentro_del_horario_no_es_una_salida(db_session, fence, drive):
    drive(local("21:58:50"), 0, 300, 500)
    drive(local("23:00:00"), 2000, 2000)

    [event] = events(db_session)
    assert event.is_alert is False


def test_c14_solo_se_vigilan_los_camiones_elegidos(db_session, test_org, fence, drive):
    other = Truck(id=2, plate="OTRO22", organization_id=test_org.id)
    db_session.add(other)
    fence.all_trucks = False
    fence.selected = [GeofenceTruck(truck_id=2)]
    db_session.commit()

    drive(local("23:00:00"), 0, 300, 500)
    assert events(db_session) == []

    fence.selected.append(GeofenceTruck(truck_id=1))
    db_session.commit()
    drive(local("23:10:00"), 0, 300, 500)
    assert len(events(db_session)) == 1


def test_c15_una_zona_deshabilitada_no_genera_eventos(db_session, fence, drive):
    fence.enabled = False
    db_session.commit()

    drive(local("23:00:00"), 0, 300, 500)

    assert events(db_session) == []


def test_c17_un_error_en_las_geocercas_no_pierde_el_punto(
    db_session, fence, drive, monkeypatch
):
    def broken(*_args):
        raise RuntimeError("falla a propósito")

    monkeypatch.setattr(geofence_detection, "_evaluate", broken)
    results = drive(local("23:00:00"), 0, 300)

    assert [r["status"] for r in results] == ["accepted", "accepted"]
    assert db_session.query(TrackingPoint).count() == 2


def test_la_zona_de_otra_organizacion_no_ve_al_camion(db_session, test_org2, fence, drive):
    fence.organization_id = test_org2.id
    db_session.commit()

    drive(local("23:00:00"), 0, 300, 500)

    assert events(db_session) == []


# --- API ----------------------------------------------------------------------

BASE = {"name": "Base", "lat": CENTER[0], "lng": CENTER[1], "radius_m": 200}


def test_alta_edicion_y_baja(admin_client, test_truck):
    created = admin_client.post(
        "/geofences", json={**BASE, "alert_from": "22:00", "alert_to": "06:00"}
    )
    assert created.status_code == 201
    body = created.json()
    assert (body["alert_from"], body["truck_ids"]) == ("22:00:00", None)
    assert (body["alert_on_exit"], body["alert_on_enter"], body["enabled"]) == (True, False, True)

    url = f"/geofences/{body['id']}"
    changed = admin_client.patch(
        url, json={"name": "Playa", "alert_from": None, "alert_to": None, "truck_ids": [1]}
    ).json()
    assert (changed["name"], changed["alert_from"], changed["truck_ids"]) == ("Playa", None, [1])
    assert admin_client.patch(url, json={"radius_m": 300}).json()["truck_ids"] == [1]
    assert admin_client.patch(url, json={"truck_ids": None}).json()["truck_ids"] is None
    assert [z["name"] for z in admin_client.get("/geofences").json()] == ["Playa"]

    assert admin_client.delete(url).status_code == 204
    assert admin_client.get("/geofences").json() == []


def test_un_nombre_repetido_responde_400(admin_client):
    assert admin_client.post("/geofences", json=BASE).status_code == 201
    assert admin_client.post("/geofences", json=BASE).status_code == 400


@pytest.mark.parametrize(
    "change", [{"radius_m": 300}, {"lat": -31.4201, "lng": CENTER[1]}, {"enabled": False}]
)
def test_c16_mover_la_zona_reinicia_el_estado(db_session, admin_client, fence, drive, change):
    drive(local("23:00:00"), 0)

    assert admin_client.patch(f"/geofences/{fence.id}", json=change).status_code == 200

    assert db_session.query(GeofenceState).count() == 0
    drive(local("23:10:00"), 900, 900)
    assert events(db_session) == []


def test_editar_el_nombre_no_pierde_una_salida_en_curso(db_session, admin_client, fence, drive):
    drive(local("23:00:00"), 0, 300)

    admin_client.patch(f"/geofences/{fence.id}", json={"name": "Playa", "radius_m": 200})
    drive(local("23:01:00"), 500)

    [event] = events(db_session)
    assert event.geofence_name == "Playa"


def test_excluir_un_camion_borra_su_estado(db_session, test_org, admin_client, fence, drive):
    db_session.add(Truck(id=2, plate="OTRO22", organization_id=test_org.id))
    db_session.commit()
    drive(local("23:00:00"), 0)

    admin_client.patch(f"/geofences/{fence.id}", json={"truck_ids": [1, 2]})
    assert db_session.query(GeofenceState).count() == 1
    admin_client.patch(f"/geofences/{fence.id}", json={"truck_ids": [2]})
    assert db_session.query(GeofenceState).count() == 0


def test_c18_un_member_lee_pero_no_modifica(client, test_user, fence):
    app.dependency_overrides[get_current_user] = lambda: test_user

    assert len(client.get("/geofences").json()) == 1
    assert client.get("/geofences/events").status_code == 200
    assert client.post("/geofences", json={**BASE, "name": "Otra"}).status_code == 403
    assert client.patch(f"/geofences/{fence.id}", json={"name": "Otra"}).status_code == 403
    assert client.delete(f"/geofences/{fence.id}").status_code == 403


def test_c19_una_zona_ajena_responde_404(db_session, admin_client, test_org2, fence):
    fence.organization_id = test_org2.id
    db_session.commit()

    assert admin_client.get("/geofences").json() == []
    assert admin_client.patch(f"/geofences/{fence.id}", json={"name": "X1"}).status_code == 404
    assert admin_client.delete(f"/geofences/{fence.id}").status_code == 404
    db_session.refresh(fence)
    assert fence.name == "Base"


def test_c20_no_se_puede_elegir_un_camion_ajeno(db_session, admin_client, test_org2, fence):
    db_session.add(Truck(id=9, plate="AJENO9", organization_id=test_org2.id))
    db_session.commit()

    created = admin_client.post("/geofences", json={**BASE, "name": "Otra", "truck_ids": [9]})
    assert created.status_code == 404
    assert (
        admin_client.patch(f"/geofences/{fence.id}", json={"truck_ids": [9]}).status_code == 404
    )
    assert db_session.query(Geofence).count() == 1
    assert db_session.query(GeofenceTruck).count() == 0


@pytest.mark.parametrize(
    "wrong",
    [
        {"radius_m": 149},
        {"radius_m": 5001},
        {"alert_from": "22:00"},
        {"alert_to": "06:00"},
        {"alert_from": "22:00", "alert_to": "22:00"},
        {"alert_from": "22:00Z", "alert_to": "06:00Z"},
        {"truck_ids": []},
        {"name": " "},
        {"lat": 91, "lng": 0},
        {"otro": 1},
    ],
)
def test_c21_datos_invalidos(admin_client, fence, wrong):
    assert (
        admin_client.post("/geofences", json={**BASE, "name": "Otra", **wrong}).status_code == 422
    )
    assert admin_client.patch(f"/geofences/{fence.id}", json=wrong).status_code == 422


@pytest.mark.parametrize("field", ["name", "radius_m", "alert_on_exit", "enabled"])
def test_editar_no_acepta_nulos(admin_client, fence, field):
    assert admin_client.patch(f"/geofences/{fence.id}", json={field: None}).status_code == 422


def _events_url(**params) -> tuple[str, dict]:
    start = datetime.now(UTC) - timedelta(days=3)
    return "/geofences/events", {"from": start.isoformat(), **params}


def _get_events(client, **params) -> dict:
    url, query = _events_url(**params)
    response = client.get(url, params=query)
    assert response.status_code == 200, response.text
    return response.json()


def test_c22_borrar_la_zona_conserva_sus_eventos(admin_client, fence, drive):
    drive(local("23:00:00"), 0, 300, 500)

    assert admin_client.delete(f"/geofences/{fence.id}").status_code == 204

    [event] = _get_events(admin_client)["items"]
    assert event["geofence_id"] is None
    assert (event["geofence_name"], event["geofence_radius_m"]) == ("Base", 200)
    assert (event["geofence_alert_from"], event["geofence_alert_to"]) == ("22:00:00", "06:00:00")
    assert event["plate"] == "TEST123"
    assert datetime.fromisoformat(event["occurred_at"]) == local("23:00:10")


def test_los_eventos_se_filtran_y_paginan(admin_client, fence, drive):
    drive(local("12:00:00"), 0, 300, 500)
    drive(local("23:00:00"), 0, 0, 300, 500)

    page = _get_events(admin_client, limit=1)
    assert page["total"] == 3
    assert [e["kind"] for e in page["items"]] == ["exit"]
    assert _get_events(admin_client, limit=1, offset=1)["items"][0]["kind"] == "enter"
    assert _get_events(admin_client, only_alerts=True)["total"] == 1
    assert _get_events(admin_client, truck_id=99)["total"] == 0
    assert _get_events(admin_client, geofence_id=fence.id)["total"] == 3
    assert _get_events(admin_client, to=local("13:00:00").isoformat())["total"] == 1


def test_c23_transferir_el_camion_no_lleva_eventos_ni_estado(
    db_session, platform_client, platform_user, test_org2, test_truck, fence, drive
):
    drive(local("23:00:00"), 0, 300, 500)
    fence.all_trucks = False
    fence.selected = [GeofenceTruck(truck_id=test_truck.id)]
    db_session.commit()

    moved = platform_client.patch(
        f"/trucks/{test_truck.id}/organization", json={"organization_id": test_org2.id}
    )
    assert moved.status_code == 200
    assert db_session.query(GeofenceState).count() == 0
    assert db_session.query(GeofenceTruck).count() == 0

    new_owner = User(
        username="nuevo", email="nuevo@example.com", full_name="Nuevo", hashed_password="x",
        organization_id=test_org2.id, role="org_admin",
    )
    db_session.add(new_owner)
    fence.organization_id = test_org2.id
    fence.all_trucks = True
    db_session.commit()
    app.dependency_overrides[get_current_user] = lambda: new_owner
    assert _get_events(platform_client)["total"] == 0

    # Lo que llega tarde, medido antes de la transferencia, tampoco es de la nueva.
    drive(local("23:30:00"), 0, 300, 500)
    assert db_session.query(GeofenceEvent).count() == 1
