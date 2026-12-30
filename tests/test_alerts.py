"""Alertas de ingesta: agrupación por equipo y problema, y sus endpoints."""

import re
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from source.database.database import get_db
from source.main import app
from source.models.alert import Alert, AlertOccurrence
from source.models.device import Device, DeviceAssignment
from source.models.truck import Truck
from source.services.auth import get_current_user
from source.services.devices import provision_device, reassign_device, revoke_device


def _ingest(client, token, points):
    return client.post(
        "/devices/ingest",
        json={"batch_id": str(uuid4()), "points": points},
        headers={"Authorization": f"Bearer {token}"},
    )


def _no_assignment_point(sequence):
    before = datetime.now(UTC) - timedelta(minutes=5)
    return {
        "sequence": sequence,
        "lat": -31.4,
        "long": -64.2,
        "speed": 20,
        "heading": 90,
        "recorded_at": before.isoformat(),
    }


def _make_device_reject_no_assignment(db_session, test_truck, identifier):
    """Aprovisiona un equipo cuya asignación empieza mañana: todo punto cae en `no_assignment`."""
    token = provision_device(db_session, identifier, test_truck.id)
    device = db_session.query(Device).filter_by(identifier=identifier).one()
    assignment = db_session.query(DeviceAssignment).filter_by(device_id=device.id).one()
    assignment.valid_from = datetime.now(UTC) + timedelta(days=1)
    db_session.commit()
    return token


@pytest.fixture()
def member_client(db_session, test_user):
    """Sesión de un `member`: puede leer, no puede cerrar."""

    def override_get_db():
        try:
            yield db_session
        finally:
            pass

    def override_current_user():
        return test_user

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = override_current_user
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _add_open_alert(db_session, organization_id, identifier, problem_type):
    device = Device(
        identifier=identifier,
        token_hash=(identifier * 8)[:64].ljust(64, "0"),
        organization_id=organization_id,
    )
    db_session.add(device)
    db_session.commit()
    alert = Alert(
        organization_id=organization_id,
        device_id=device.id,
        problem_type=problem_type,
        status="open",
    )
    db_session.add(alert)
    db_session.commit()
    return alert


def test_rejections_group_into_a_single_open_alert(
    client, test_truck, test_org, db_session
):
    token = _make_device_reject_no_assignment(db_session, test_truck, "ALERT-01")

    first = _ingest(client, token, [_no_assignment_point(1)])
    second = _ingest(client, token, [_no_assignment_point(2)])

    assert first.json()["results"][0]["reason"] == "no_assignment"
    assert second.json()["results"][0]["reason"] == "no_assignment"
    alerts = db_session.query(Alert).all()
    assert len(alerts) == 1
    assert alerts[0].problem_type == "no_assignment"
    assert alerts[0].status == "open"
    assert alerts[0].organization_id == test_org.id
    assert len(alerts[0].occurrences) == 2
    assert db_session.query(AlertOccurrence).count() == 2


def test_different_problem_types_make_separate_alerts(client, test_truck, db_session):
    token = _make_device_reject_no_assignment(db_session, test_truck, "ALERT-02")

    _ingest(client, token, [_no_assignment_point(1)])
    _ingest(client, token, [["malformed"]])

    alerts = db_session.query(Alert).order_by(Alert.problem_type).all()
    assert {alert.problem_type for alert in alerts} == {"invalid_point", "no_assignment"}


def test_a_closed_alert_that_recurs_opens_a_linked_one(
    client, test_truck, db_session
):
    token = _make_device_reject_no_assignment(db_session, test_truck, "ALERT-03")

    _ingest(client, token, [_no_assignment_point(1)])
    closed = db_session.query(Alert).one()
    closed.status = "closed"
    closed.closed_at = datetime.now(UTC)
    db_session.commit()

    _ingest(client, token, [_no_assignment_point(2)])

    alerts = db_session.query(Alert).order_by(Alert.id).all()
    assert [alert.status for alert in alerts] == ["closed", "open"]
    assert alerts[1].previous_alert_id == closed.id


def test_admin_lists_open_alerts_with_occurrence_count(
    admin_client, db_session, test_org
):
    _add_open_alert(db_session, test_org.id, "ALERT-04", "invalid_point")

    response = admin_client.get("/alerts")

    assert response.status_code == 200
    body = response.json()
    assert len(body) == 1
    assert body[0]["problem_type"] == "invalid_point"
    assert body[0]["device"] == "ALERT-04"
    assert body[0]["occurrences"] == 0


def test_alerts_are_scoped_to_the_users_organization(
    admin_client, db_session, test_org, test_org2
):
    _add_open_alert(db_session, test_org.id, "ALERT-OWN", "no_truck")
    _add_open_alert(db_session, test_org2.id, "ALERT-FOREIGN", "no_truck")

    body = admin_client.get("/alerts").json()

    assert [alert["device"] for alert in body] == ["ALERT-OWN"]


def test_admin_closes_an_alert(admin_client, db_session, test_org):
    alert = _add_open_alert(db_session, test_org.id, "ALERT-05", "inactive_truck")

    response = admin_client.post(f"/alerts/{alert.id}/close")

    assert response.status_code == 200
    db_session.refresh(alert)
    assert alert.status == "closed"
    assert alert.closed_at is not None


def test_closing_an_already_closed_alert_is_rejected(
    admin_client, db_session, test_org
):
    alert = _add_open_alert(db_session, test_org.id, "ALERT-06", "no_truck")
    admin_client.post(f"/alerts/{alert.id}/close")

    assert admin_client.post(f"/alerts/{alert.id}/close").status_code == 400


def test_closing_a_foreign_alert_looks_like_a_missing_one(
    admin_client, db_session, test_org2
):
    alert = _add_open_alert(db_session, test_org2.id, "ALERT-07", "no_truck")

    assert admin_client.post(f"/alerts/{alert.id}/close").status_code == 404
    db_session.refresh(alert)
    assert alert.status == "open"


def test_a_member_can_read_but_not_close(member_client, db_session, test_org):
    alert = _add_open_alert(db_session, test_org.id, "ALERT-08", "no_truck")

    assert member_client.get("/alerts").status_code == 200
    assert member_client.post(f"/alerts/{alert.id}/close").status_code == 403


# --- patente del camión donde está el equipo --------------------------------


def _camion(db, organizacion, camion_id, patente, **datos):
    db.add(Truck(id=camion_id, plate=patente, organization_id=organizacion.id, **datos))
    db.commit()


def _instalar(db, alerta, camion_id, *, hasta=None):
    """Asigna el equipo de la alerta a un camión; con `hasta`, la asignación ya se cerró."""
    db.add(
        DeviceAssignment(
            device_id=alerta.device_id,
            truck_id=camion_id,
            valid_from=datetime.now(UTC) - timedelta(days=2),
            valid_to=hasta,
        )
    )
    db.commit()


def _patentes(client):
    """`plate` de cada alerta, por equipo."""
    respuesta = client.get("/alerts")
    assert respuesta.status_code == 200, respuesta.text
    return {a["device"]: a["plate"] for a in respuesta.json()}


def _equipo_con_alerta(db, identificador, camion_id):
    """Un equipo dado de alta como en la app, con una alerta de su organización."""
    provision_device(db, identificador, camion_id)
    equipo = db.query(Device).filter_by(identifier=identificador).one()
    db.add(
        Alert(
            organization_id=equipo.organization_id,
            device_id=equipo.id,
            problem_type="invalid_point",
        )
    )
    db.commit()
    return equipo


def test_la_alerta_trae_la_patente_y_conserva_lo_demas(
    admin_client, db_session, test_org, test_truck
):
    alerta = _add_open_alert(db_session, test_org.id, "EQ-1", "invalid_point")
    _instalar(db_session, alerta, test_truck.id)

    (fila,) = admin_client.get("/alerts").json()
    assert fila["plate"] == "TEST123"
    assert set(fila) == {
        "id",
        "device",
        "problem_type",
        "organization_id",
        "created_at",
        "latest_occurrence_at",
        "occurrences",
        "plate",
    }
    assert (fila["id"], fila["device"], fila["occurrences"]) == (alerta.id, "EQ-1", 0)


def test_un_integrante_tambien_ve_la_patente(member_client, db_session, test_org, test_truck):
    alerta = _add_open_alert(db_session, test_org.id, "EQ-1", "invalid_point")
    _instalar(db_session, alerta, test_truck.id)
    assert _patentes(member_client) == {"EQ-1": "TEST123"}


def test_sin_asignacion_abierta_no_hay_patente(admin_client, db_session, test_org, test_truck):
    _add_open_alert(db_session, test_org.id, "EQ-NUNCA", "invalid_point")
    cerrada = _add_open_alert(db_session, test_org.id, "EQ-CERRADA", "invalid_point")
    _instalar(db_session, cerrada, test_truck.id, hasta=datetime.now(UTC) - timedelta(days=1))

    assert _patentes(admin_client) == {"EQ-NUNCA": None, "EQ-CERRADA": None}


def test_un_equipo_revocado_no_tiene_patente(admin_client, db_session, test_truck):
    equipo = _equipo_con_alerta(db_session, "EQ-1", test_truck.id)
    assert _patentes(admin_client) == {"EQ-1": "TEST123"}
    revoke_device(db_session, equipo.id)
    assert _patentes(admin_client) == {"EQ-1": None}


def test_un_camion_inactivo_conserva_la_patente(admin_client, db_session, test_org):
    """Es justo el caso de las alertas por camión inactivo: el equipo sigue instalado."""
    _camion(db_session, test_org, 2, "INACT1", active=False)
    alerta = _add_open_alert(db_session, test_org.id, "EQ-1", "inactive_truck")
    _instalar(db_session, alerta, 2)
    assert _patentes(admin_client) == {"EQ-1": "INACT1"}


def test_equipo_reasignado_dentro_de_la_empresa(admin_client, db_session, test_org, test_truck):
    """Vale el camión de hoy, también para una alerta anterior al cambio."""
    _camion(db_session, test_org, 2, "NUEVO22")
    equipo = _equipo_con_alerta(db_session, "EQ-1", test_truck.id)
    assert _patentes(admin_client) == {"EQ-1": "TEST123"}

    reassign_device(db_session, equipo.id, 2)
    assert _patentes(admin_client) == {"EQ-1": "NUEVO22"}


def test_cada_alerta_con_la_patente_de_su_equipo(admin_client, db_session, test_org, test_truck):
    """Dos alertas del mismo equipo, otra de otro y una sin camión, sin cruzarse."""
    _camion(db_session, test_org, 2, "BBB222")
    uno = _equipo_con_alerta(db_session, "EQ-1", test_truck.id)
    _equipo_con_alerta(db_session, "EQ-2", 2)
    db_session.add(
        Alert(organization_id=test_org.id, device_id=uno.id, problem_type="no_gps_fix")
    )
    db_session.commit()
    _add_open_alert(db_session, test_org.id, "EQ-3", "invalid_point")

    filas = admin_client.get("/alerts").json()
    assert sorted((f["device"], f["problem_type"], f["plate"] or "-") for f in filas) == [
        ("EQ-1", "invalid_point", "TEST123"),
        ("EQ-1", "no_gps_fix", "TEST123"),
        ("EQ-2", "invalid_point", "BBB222"),
        ("EQ-3", "invalid_point", "-"),
    ]


@pytest.fixture()
def transferida(admin_client, db_session, admin_user, platform_user, test_org, test_org2):
    """Una alerta de la empresa A y otra de la B, del mismo equipo: su camión pasó de A a B."""
    _camion(db_session, test_org, 7, "AJENA77")
    equipo = _equipo_con_alerta(db_session, "EQ-1", 7)
    app.dependency_overrides[get_current_user] = lambda: platform_user
    respuesta = admin_client.patch(
        "/trucks/7/organization", json={"organization_id": test_org2.id}
    )
    assert respuesta.status_code == 200, respuesta.text
    db_session.add(
        Alert(organization_id=test_org2.id, device_id=equipo.id, problem_type="no_gps_fix")
    )
    db_session.commit()
    app.dependency_overrides[get_current_user] = lambda: admin_user


def test_la_empresa_anterior_no_ve_la_patente_del_camion_transferido(admin_client, transferida):
    respuesta = admin_client.get("/alerts")
    (fila,) = respuesta.json()
    assert (fila["device"], fila["plate"]) == ("EQ-1", None)
    assert "AJENA77" not in respuesta.text


def test_la_empresa_nueva_ve_la_patente(
    admin_client, db_session, test_user, test_org2, transferida
):
    test_user.organization_id = test_org2.id
    db_session.commit()
    app.dependency_overrides[get_current_user] = lambda: test_user
    (fila,) = admin_client.get("/alerts").json()
    assert (fila["problem_type"], fila["plate"]) == ("no_gps_fix", "AJENA77")


def test_plataforma_tiene_la_misma_regla(
    admin_client, platform_user, transferida, test_org, test_org2
):
    app.dependency_overrides[get_current_user] = lambda: platform_user
    filas = admin_client.get("/alerts").json()
    assert {f["organization_id"]: f["plate"] for f in filas} == {
        test_org.id: None,
        test_org2.id: "AJENA77",
    }


def test_un_equipo_propio_en_un_camion_ajeno_no_da_la_patente(
    admin_client, db_session, test_org, test_org2
):
    """El equipo sigue figurando como propio: igual manda de quién es el camión."""
    _camion(db_session, test_org2, 7, "AJENA77")
    alerta = _add_open_alert(db_session, test_org.id, "EQ-1", "invalid_point")
    _instalar(db_session, alerta, 7)

    respuesta = admin_client.get("/alerts")
    assert [f["plate"] for f in respuesta.json()] == [None]
    assert "AJENA77" not in respuesta.text


@contextmanager
def _consultas_de_patentes(db):
    """Las consultas que leen camiones o asignaciones."""
    halladas = []

    def consulta(_conn, _cursor, sentencia, *_resto):
        if re.search(r"\b(trucks|device_assignments)\b", sentencia.lower()):
            halladas.append(sentencia)

    motor = db.get_bind()
    event.listen(motor, "before_cursor_execute", consulta)
    try:
        yield halladas
    finally:
        event.remove(motor, "before_cursor_execute", consulta)


def test_las_patentes_no_se_consultan_por_alerta(admin_client, db_session, test_org):
    cuentas = []
    for total in (1, 12):
        for i in range(db_session.query(Truck).count() + 1, total + 1):
            _camion(db_session, test_org, i, f"TR{i}")
            _equipo_con_alerta(db_session, f"EQ-{i}", i)
        db_session.expire_all()  # que nada salga de lo ya leído por la sesión
        with _consultas_de_patentes(db_session) as halladas:
            patentes = _patentes(admin_client)
        assert patentes == {f"EQ-{i}": f"TR{i}" for i in range(1, total + 1)}
        cuentas.append(len(halladas))
    assert cuentas[0] >= 1  # el espía ve la consulta: el test no pasa en falso
    assert cuentas[0] == cuentas[1]
