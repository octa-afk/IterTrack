"""Regresiones de la auditoría de seguridad de diciembre de 2026."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from source import models
from source.database.database import get_db
from source.main import app
from source.models.user import User
from source.services import auth
from source.services.auth import create_access_token, hash_password
from source.services.devices import provision_device
from source.services.routing import RouteResult, get_router

PASSWORD = "SeguraABC1234"


@pytest.fixture()
def api(db_session):
    app.dependency_overrides[get_db] = lambda: db_session
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def _user(db, org, username, role="member"):
    db.add(
        User(
            username=username,
            email=f"{username}@example.com",
            full_name=username,
            hashed_password=hash_password(PASSWORD),
            organization_id=org.id,
            role=role,
        )
    )
    db.commit()
    return {"Authorization": f"Bearer {create_access_token({'sub': username})}"}


def _point(db, at, lat):
    db.add(
        models.TrackingPoint(
            truck_id=1, lat=lat, long=-64.1, speed=50, heading=1, recorded_at=at
        )
    )
    db.commit()


class _Router:
    name = "osrm"

    def route(self, points):
        return RouteResult(points=points, distance_m=1, duration_s=1, provider="osrm")


@pytest.fixture()
def transferred(api, db_session, test_org, test_org2, test_truck):
    """Camión 1 con historial y viaje en A, reasignado a B, que ya reportó en B."""
    db = db_session
    a = _user(db, test_org, "ana", "org_admin")
    b = _user(db, test_org2, "beto", "org_admin")
    staff = _user(db, test_org, "staff", "platform_admin")
    token = provision_device(db, "TRANSFER-1", 1)
    device = db.query(models.Device).one()
    db.query(models.DeviceAssignment).one().valid_from = datetime.now(UTC) - timedelta(hours=3)
    _point(db, datetime.now(UTC) - timedelta(hours=1), -31.1)
    charger = models.Charger(organization_id=test_org.id, name="Dador")
    db.add(charger)
    db.flush()
    trip = models.Trip(
        organization_id=test_org.id,
        charger_id=charger.id,
        truck_id=1,
        departure_at=datetime.now(UTC),
    )
    db.add(trip)
    db.flush()
    db.add(models.TripStop(trip_id=trip.id, seq=1, address="Calle 1", lat=-31.5, lng=-64.5))
    db.commit()
    _ingest(api, token, sequence=1, lat=-31.2)
    _ingest(api, token, sequence=2, lat=999)  # rechazado: abre una alerta en A
    response = api.patch(
        "/trucks/1/organization", json={"organization_id": test_org2.id}, headers=staff
    )
    assert response.status_code == 200
    return {"a": a, "b": b, "staff": staff, "trip": trip.id, "token": token, "device": device}


def _ingest(api, token, **changes):
    point = {
        "sequence": 1,
        "lat": -31.0,
        "long": -64.0,
        "speed": 10,
        "heading": 1,
        "recorded_at": datetime.now(UTC).isoformat(),
        **changes,
    }
    return api.post(
        "/devices/ingest",
        json={"batch_id": str(uuid4()), "points": [point]},
        headers={"Authorization": f"Bearer {token}"},
    )


def test_la_empresa_nueva_no_ve_el_historial_anterior(api, transferred):
    b = transferred["b"]
    assert api.get("/trucks/1/iter", headers=b).json() == []
    assert api.get("/trucks/1/location", headers=b).status_code == 404
    assert api.get("/trucks/live", headers=b).json()[0]["lat"] is None
    assert api.get("/reports/positions", headers=b).json()["items"] == []
    assert api.get("/reports/summary", headers=b).json()[0]["points"] == 0
    assert api.get("/reports/logs", headers=b).json()["items"] == []
    assert api.get("/alerts", headers=b).json() == []


def test_la_empresa_nueva_ve_lo_que_pasa_desde_el_traspaso(api, transferred):
    b = transferred["b"]
    result = _ingest(api, transferred["token"], sequence=3, lat=-32.7).json()
    assert result["results"][0]["status"] == "accepted"
    assert [p["lat"] for p in api.get("/trucks/1/iter", headers=b).json()] == [-32.7]
    assert api.get("/trucks/1/location", headers=b).json()["lat"] == -32.7
    assert api.get("/trucks/live", headers=b).json()[0]["lat"] == -32.7
    assert len(api.get("/reports/positions", headers=b).json()["items"]) == 1
    assert len(api.get("/reports/logs", headers=b).json()["items"]) == 1


def test_la_plataforma_sigue_viendo_todo(api, transferred):
    assert len(api.get("/reports/positions", headers=transferred["staff"]).json()["items"]) == 2


def test_borrar_el_historial_no_toca_el_de_la_empresa_anterior(api, db_session, transferred):
    _ingest(api, transferred["token"], sequence=3, lat=-32.7)
    assert api.delete("/trucks/1/iter", headers=transferred["b"]).status_code == 204
    assert {p.lat for p in db_session.query(models.TrackingPoint)} == {-31.1, -31.2}


def test_la_empresa_anterior_no_ve_la_posicion_actual(api, db_session, transferred):
    _point(db_session, datetime.now(UTC), -32.7)
    app.dependency_overrides[get_router] = lambda: _Router()
    trip = f"/trips/{transferred['trip']}"
    assert api.get(trip, headers=transferred["a"]).json()["status"] == "cancelled"
    assert api.get(f"{trip}/route", headers=transferred["a"]).status_code == 409


def test_un_rechazo_posterior_no_suma_a_la_alerta_de_la_empresa_anterior(api, transferred):
    _ingest(api, transferred["token"], sequence=4, lat=999)
    assert [a["occurrences"] for a in api.get("/alerts", headers=transferred["a"]).json()] == [1]
    assert [a["occurrences"] for a in api.get("/alerts", headers=transferred["b"]).json()] == [1]


def test_reasignar_a_la_misma_organizacion_no_oculta_su_historial(api, test_org2, transferred):
    response = api.patch(
        "/trucks/1/organization",
        json={"organization_id": test_org2.id},
        headers=transferred["staff"],
    )
    assert response.status_code == 400


@pytest.mark.parametrize("field", ["speed", "heading", "lat", "sequence"])
@pytest.mark.parametrize("value", ["Infinity", "NaN", "99999999999999999999"])
def test_un_numero_imposible_se_rechaza_sin_romper_la_respuesta(
    api, db_session, test_truck, field, value
):
    if (field, value) == ("speed", "99999999999999999999"):
        pytest.skip("es un float finito")
    token = provision_device(db_session, "INF-1", 1)
    fields = {"sequence": "1", "lat": "-31", "long": "-64", "speed": "5", "heading": "1"}
    fields[field] = value
    fields["recorded_at"] = f'"{(datetime.now(UTC) + timedelta(seconds=1)).isoformat()}"'
    point = ",".join(f'"{k}":{v}' for k, v in fields.items())
    response = api.post(
        "/devices/ingest",
        content=f'{{"batch_id":"{uuid4()}","points":[{{{point}}}]}}',
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    assert response.status_code == 200
    assert response.json()["results"][0]["status"] == "rejected"


def test_el_login_gasta_bcrypt_aunque_el_usuario_no_exista(api, monkeypatch):
    calls = []

    def verify(*args):
        calls.append(args)
        return True

    monkeypatch.setattr(auth, "verify_password", verify)
    response = api.post("/auth/login", data={"username": "nadie", "password": "x"})
    assert response.status_code == 401
    assert len(calls) == 1


def test_sin_codigo_valido_el_registro_no_revela_usuarios(api, db_session, test_org):
    _user(db_session, test_org, "ana")
    payload = {"full_name": "X", "password": PASSWORD, "invitation_code": "malo"}
    details = {
        api.post(
            "/auth/register", json={**payload, "username": u, "email": f"{u}@example.com"}
        ).json()["detail"]
        for u in ("ana", "nadie")
    }
    assert details == {"Código de invitación inválido"}


def test_cabeceras_de_seguridad(api):
    headers = api.get("/health").headers
    assert "script-src 'self';" in headers["content-security-policy"]
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"
    assert "strict-transport-security" not in headers
    secure = TestClient(app, base_url="https://testserver").get("/health").headers
    assert secure["strict-transport-security"].startswith("max-age=")
