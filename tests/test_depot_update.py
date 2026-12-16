"""PATCH /depots/{id}: edición del depósito de la organización."""

import pytest

from source.models.destination import Depot


def _depot(db_session, org, name="Central"):
    depot = Depot(organization_id=org.id, name=name, lat=-31.4, lng=-64.2, radius_m=150)
    db_session.add(depot)
    db_session.commit()
    db_session.refresh(depot)
    return depot


@pytest.fixture()
def depot(db_session, test_org):
    return _depot(db_session, test_org)


def test_edita_todos_los_campos(admin_client, depot):
    response = admin_client.patch(
        f"/depots/{depot.id}",
        json={"name": "  Norte  ", "lat": -31.3, "lng": -64.1, "radius_m": 300},
    )
    assert response.status_code == 200
    assert response.json() == {
        "id": depot.id,
        "name": "Norte",
        "lat": -31.3,
        "lng": -64.1,
        "radius_m": 300,
    }


def test_solo_cambia_lo_que_viaja(admin_client, depot):
    response = admin_client.patch(f"/depots/{depot.id}", json={"radius_m": 500})
    assert response.status_code == 200
    body = response.json()
    assert (body["name"], body["lat"], body["lng"], body["radius_m"]) == (
        "Central",
        -31.4,
        -64.2,
        500,
    )


@pytest.mark.parametrize(
    "body",
    [
        {"name": None},
        {"lat": None, "lng": None},
        {"radius_m": None},
        {"lat": -31.0},
        {"lng": -64.0},
        {"name": " a "},
        {"name": "x" * 121},
        {"lat": -91, "lng": 0},
        {"lat": 0, "lng": 181},
        {"radius_m": 9},
        {"radius_m": 5001},
        {"organization_id": 99},
    ],
)
def test_entradas_invalidas_responden_422(admin_client, depot, body):
    assert admin_client.patch(f"/depots/{depot.id}", json=body).status_code == 422


def test_nombre_duplicado_responde_400(admin_client, db_session, test_org, depot):
    other = _depot(db_session, test_org, "Sur")
    response = admin_client.patch(f"/depots/{other.id}", json={"name": "Central"})
    assert response.status_code == 400
    db_session.refresh(other)
    assert other.name == "Sur"


def test_conservar_el_propio_nombre_no_es_duplicado(admin_client, depot):
    response = admin_client.patch(f"/depots/{depot.id}", json={"name": "Central"})
    assert response.status_code == 200


def test_deposito_de_otra_organizacion_responde_404(admin_client, db_session, test_org2):
    foreign = _depot(db_session, test_org2, "Ajeno")
    response = admin_client.patch(f"/depots/{foreign.id}", json={"radius_m": 300})
    assert response.status_code == 404
    db_session.refresh(foreign)
    assert foreign.radius_m == 150


def test_deposito_inexistente_responde_404(admin_client):
    assert admin_client.patch("/depots/9999", json={"radius_m": 300}).status_code == 404


@pytest.mark.parametrize("role", ["member", "platform_admin"])
def test_solo_un_org_admin_puede_editar(admin_client, admin_user, depot, role):
    admin_user.role = role
    response = admin_client.patch(f"/depots/{depot.id}", json={"radius_m": 300})
    assert response.status_code == 403
