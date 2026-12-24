from types import SimpleNamespace
from typing import cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from source import schemas
from source.database.database import get_db
from source.main import app
from source.services import tracking
from source.services.auth import get_current_user


class SesionFalsa:
    """Sesión mínima con un dialecto dado; anota el SQL que se le pide ejecutar."""

    def __init__(self, dialecto: str) -> None:
        self.dialecto = dialecto
        self.ejecutado: list[tuple[str, dict[str, object] | None]] = []

    def get_bind(self) -> SimpleNamespace:
        return SimpleNamespace(dialect=SimpleNamespace(name=self.dialecto))

    def execute(self, sentencia: object, parametros: dict[str, object] | None = None) -> None:
        self.ejecutado.append((str(sentencia), parametros))


@pytest.fixture()
def trucks_client(db_session, test_org, test_user):
    """Client con usuario autenticado para tests de trucks."""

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


def test_get_trucks_empty(trucks_client):
    response = trucks_client.get("/trucks")
    assert response.status_code == 200
    assert response.json() == []


def test_add_truck_and_list(admin_client):
    response = admin_client.post(
        "/trucks",
        json={"id": 1, "plate": "ABC123"},
    )
    assert response.status_code == 200
    trucks = admin_client.get("/trucks").json()
    assert len(trucks) == 1
    assert trucks[0]["plate"] == "ABC123"


def test_duplicate_truck_returns_400(admin_client):
    payload = {"id": 1, "plate": "ABC123"}
    assert admin_client.post("/trucks", json=payload).status_code == 200
    assert admin_client.post("/trucks", json=payload).status_code == 400


def test_new_truck_has_no_location_until_its_device_reports(admin_client):
    """El alta no inyecta un punto: la primera ubicación la manda el dispositivo."""
    assert admin_client.post("/trucks", json={"id": 2, "plate": "XYZ789"}).status_code == 200

    response = admin_client.get("/trucks/2/location")

    assert response.status_code == 404
    assert admin_client.get("/trucks/2/iter").json() == []


def test_add_truck_without_id_assigns_one(admin_client):
    response = admin_client.post("/trucks", json={"plate": "FMC1612"})
    assert response.status_code == 200
    created = response.json()["truck"]
    assert created["plate"] == "FMC1612"
    assert isinstance(created["id"], int)
    assert [t["plate"] for t in admin_client.get("/trucks").json()] == ["FMC1612"]


def test_trucks_without_id_get_distinct_ids(admin_client):
    first = admin_client.post("/trucks", json={"plate": "AAA111"}).json()["truck"]["id"]
    second = admin_client.post("/trucks", json={"plate": "BBB222"}).json()["truck"]["id"]
    assert first != second


def test_id_assigned_by_server_skips_explicit_ids(admin_client):
    assert admin_client.post("/trucks", json={"id": 5, "plate": "EXP005"}).status_code == 200
    created = admin_client.post("/trucks", json={"plate": "AUTO01"}).json()["truck"]
    assert created["id"] != 5


def test_duplicate_plate_without_id_returns_400(admin_client):
    assert admin_client.post("/trucks", json={"plate": "DUP123"}).status_code == 200
    assert admin_client.post("/trucks", json={"plate": "DUP123"}).status_code == 400


def test_plate_is_required(admin_client):
    assert admin_client.post("/trucks", json={"id": 7}).status_code == 422


def test_bloqueo_de_altas_pide_advisory_lock_en_postgresql():
    sesion = SesionFalsa("postgresql")

    tracking._lock_truck_creation(cast(Session, sesion))

    assert sesion.ejecutado == [
        ("SELECT pg_advisory_xact_lock(:key)", {"key": tracking.TRUCK_CREATION_LOCK})
    ]


def test_bloqueo_de_altas_no_ejecuta_nada_en_sqlite(db_session, monkeypatch):
    ejecutado: list[tuple[object, ...]] = []
    monkeypatch.setattr(db_session, "execute", lambda *args, **kwargs: ejecutado.append(args))

    tracking._lock_truck_creation(db_session)

    assert ejecutado == []


def test_alta_toma_el_bloqueo_antes_de_consultar_la_patente_y_el_setval(
    db_session, test_org, monkeypatch
):
    orden: list[str] = []
    bloqueo_original = tracking._lock_truck_creation
    setval_original = tracking._sync_truck_id_sequence
    consulta_original = db_session.query

    def bloqueo_espia(db: Session) -> None:
        orden.append("bloqueo")
        bloqueo_original(db)

    def setval_espia(db: Session) -> None:
        orden.append("setval")
        setval_original(db)

    def consulta_espia(*args, **kwargs):
        orden.append("consulta")
        return consulta_original(*args, **kwargs)

    monkeypatch.setattr(tracking, "_lock_truck_creation", bloqueo_espia)
    monkeypatch.setattr(tracking, "_sync_truck_id_sequence", setval_espia)
    monkeypatch.setattr(db_session, "query", consulta_espia)

    creado = tracking._persist_truck(db_session, schemas.TruckCreate(plate="SPY001"), test_org.id)

    assert creado.plate == "SPY001"
    assert orden[0] == "bloqueo"
    assert "consulta" in orden
    assert "setval" in orden


def test_alta_con_id_explicito_toma_el_bloqueo_antes_de_validar_el_id(
    db_session, test_org, monkeypatch
):
    orden: list[str] = []
    bloqueo_original = tracking._lock_truck_creation

    def bloqueo_espia(db: Session) -> None:
        orden.append("bloqueo")
        bloqueo_original(db)

    def setval_espia(db: Session) -> None:
        orden.append("setval")

    consulta_original = db_session.query

    def consulta_espia(*args, **kwargs):
        orden.append("consulta")
        return consulta_original(*args, **kwargs)

    monkeypatch.setattr(tracking, "_lock_truck_creation", bloqueo_espia)
    monkeypatch.setattr(tracking, "_sync_truck_id_sequence", setval_espia)
    monkeypatch.setattr(db_session, "query", consulta_espia)

    tracking._persist_truck(db_session, schemas.TruckCreate(plate="SPY002", id=901), test_org.id)

    assert orden[0] == "bloqueo"
    assert "consulta" in orden
    assert "setval" not in orden
