"""Mi perfil: `PATCH /auth/me` y `POST /auth/me/password`."""

import pytest
from fastapi.testclient import TestClient

from source.database.config import settings
from source.database.database import get_db
from source.main import app
from source.models.user import User
from source.services.auth import hash_password

PASSWORD = "SeguraABC1234"
NEW_PASSWORD = "OtraClave98765"


def _user(db_session, org, username="ana"):
    user = User(
        username=username,
        email=f"{username}@example.com",
        full_name="Ana Perez",
        hashed_password=hash_password(PASSWORD),
        organization_id=org.id,
    )
    db_session.add(user)
    db_session.commit()
    return user


def _login(client, password=PASSWORD, username="ana"):
    return client.post("/auth/login", data={"username": username, "password": password})


@pytest.fixture()
def profile_client(db_session, test_org):
    """Cliente autenticado con un JWT real; sólo se reemplaza la base."""
    _user(db_session, test_org)
    app.dependency_overrides[get_db] = lambda: db_session
    with TestClient(app) as client:
        client.headers["Authorization"] = f"Bearer {_login(client).json()['access_token']}"
        yield client
    app.dependency_overrides.clear()


def test_update_only_sent_fields(profile_client):
    response = profile_client.patch("/auth/me", json={"full_name": "  Ana Gomez  "})
    assert response.status_code == 200
    assert response.json()["full_name"] == "Ana Gomez"
    assert response.json()["email"] == "ana@example.com"


@pytest.mark.parametrize(
    "payload",
    [
        {"full_name": None},
        {"full_name": "   "},
        {"email": None},
        {"email": "no-es-un-email"},
        {"role": "platform_admin"},
        {"username": "otra"},
    ],
)
def test_update_rejects_invalid_payload(profile_client, payload):
    assert profile_client.patch("/auth/me", json=payload).status_code == 422


def test_update_rejects_email_of_another_user(profile_client, db_session, test_org):
    _user(db_session, test_org, "beto")
    response = profile_client.patch("/auth/me", json={"email": "beto@example.com"})
    assert response.status_code == 400


def test_change_password(profile_client):
    response = profile_client.post(
        "/auth/me/password",
        json={"current_password": PASSWORD, "new_password": NEW_PASSWORD},
    )
    assert response.status_code == 204
    assert _login(profile_client).status_code == 401
    assert _login(profile_client, NEW_PASSWORD).status_code == 200


def test_change_password_limits_wrong_attempts(profile_client):
    body = {"current_password": "incorrecta", "new_password": NEW_PASSWORD}
    for _ in range(settings.login_max_failures_per_user):
        assert profile_client.post("/auth/me/password", json=body).status_code == 400
    assert profile_client.post("/auth/me/password", json=body).status_code == 429


def test_change_password_rejects_weak_password(profile_client):
    response = profile_client.post(
        "/auth/me/password",
        json={"current_password": PASSWORD, "new_password": "sololetraslargas"},
    )
    assert response.status_code == 422


def test_demo_account_is_read_only(profile_client, monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", True)
    monkeypatch.setattr(settings, "demo_username", "ana")
    monkeypatch.setattr(settings, "demo_password", PASSWORD)
    assert profile_client.patch("/auth/me", json={"full_name": "X"}).status_code == 403
    response = profile_client.post(
        "/auth/me/password",
        json={"current_password": PASSWORD, "new_password": NEW_PASSWORD},
    )
    assert response.status_code == 403


def test_profile_requires_token(profile_client):
    del profile_client.headers["Authorization"]
    assert profile_client.patch("/auth/me", json={"full_name": "X"}).status_code == 401
