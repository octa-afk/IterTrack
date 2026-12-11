import pytest
from sqlalchemy.exc import IntegrityError

from source.models.device import Device

IMEI = "356307042441013"


def test_default_protocol_is_http(admin_client, test_truck):
    response = admin_client.post(
        "/devices", json={"identifier": "AA:BB:CC:DD:EE:10", "truck_id": test_truck.id}
    )
    assert response.status_code == 201
    assert response.json()["protocol"] == "http"


def test_teltonika_device_with_valid_imei(admin_client, db_session, test_truck):
    response = admin_client.post(
        "/devices",
        json={"identifier": IMEI, "truck_id": test_truck.id, "protocol": "teltonika"},
    )
    assert response.status_code == 201
    assert response.json()["protocol"] == "teltonika"
    assert db_session.query(Device).filter_by(identifier=IMEI).one().protocol == "teltonika"
    listed = admin_client.get("/devices").json()
    assert listed[0]["protocol"] == "teltonika"


@pytest.mark.parametrize(
    "identifier",
    [
        "12345",
        "35630704244101",
        "3563070424410134",
        "35630704244101A",
        "AA:BB:CC:DD:EE:11",
        # Dígitos Unicode: el gateway sólo recibe ASCII, así que nunca matchearían.
        "\u0663" * 15,  # dígito arábigo-índico
        "\uff11" * 15,  # dígito de ancho completo
    ],
)
def test_teltonika_rejects_invalid_imei(admin_client, test_truck, identifier):
    response = admin_client.post(
        "/devices",
        json={"identifier": identifier, "truck_id": test_truck.id, "protocol": "teltonika"},
    )
    assert response.status_code == 422


def test_unknown_protocol_returns_422(admin_client, test_truck):
    response = admin_client.post(
        "/devices",
        json={"identifier": "AA:BB:CC:DD:EE:12", "truck_id": test_truck.id, "protocol": "mqtt"},
    )
    assert response.status_code == 422


def test_check_constraint_rejects_unknown_protocol(db_session):
    db_session.add(Device(identifier="X1", token_hash="h" * 64, protocol="mqtt"))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()
