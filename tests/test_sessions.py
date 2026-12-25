"""Cerrar sesión en todos los dispositivos: `POST /auth/me/sessions/revoke`."""

from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient

from source.database.config import settings
from source.database.database import get_db
from source.main import app
from source.models.user import User
from source.services.auth import hash_password

PASSWORD = "SeguraABC1234"


def _user(db_session, org, username):
    user = User(
        username=username,
        email=f"{username}@example.com",
        full_name=username.title(),
        hashed_password=hash_password(PASSWORD),
        organization_id=org.id,
    )
    db_session.add(user)
    db_session.commit()
    return user


@pytest.fixture()
def api(db_session, test_org):
    _user(db_session, test_org, "ana")
    _user(db_session, test_org, "beto")
    app.dependency_overrides[get_db] = lambda: db_session
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def _login(api, username="ana"):
    response = api.post("/auth/login", data={"username": username, "password": PASSWORD})
    return response.json()["access_token"]


def _me(api, token):
    return api.get("/auth/me", headers={"Authorization": f"Bearer {token}"})


def _revoke(api, token):
    return api.post("/auth/me/sessions/revoke", headers={"Authorization": f"Bearer {token}"})


def test_el_login_emite_la_version_en_el_token(api):
    claims = jwt.decode(_login(api), settings.secret_key, algorithms=[settings.jwt_algorithm])
    assert claims["ver"] == 0


def test_revocar_deja_fuera_a_los_demas_y_mantiene_este(api):
    este, otro = _login(api), _login(api)
    response = _revoke(api, este)
    assert response.status_code == 200
    nuevo = response.json()["access_token"]
    assert response.json()["token_type"] == "bearer"
    assert _me(api, este).status_code == 401
    assert _me(api, otro).status_code == 401
    assert _me(api, nuevo).status_code == 200
    # Entrar de nuevo con la contraseña sigue funcionando.
    assert _me(api, _login(api)).status_code == 200


def test_se_puede_revocar_mas_de_una_vez(api):
    token = _revoke(api, _login(api)).json()["access_token"]
    segundo = _revoke(api, token)
    assert segundo.status_code == 200
    assert _me(api, token).status_code == 401
    assert _me(api, segundo.json()["access_token"]).status_code == 200


def test_otro_usuario_no_se_ve_afectado(api):
    ana, beto = _login(api), _login(api, "beto")
    _revoke(api, ana)
    assert _me(api, beto).status_code == 200


def test_un_token_anterior_a_la_migracion_sin_claim_vale_como_version_cero(api):
    legacy = jwt.encode(
        {"sub": "ana", "exp": datetime.now(UTC) + timedelta(minutes=5)},
        settings.secret_key,
        algorithm=settings.jwt_algorithm,
    )
    assert _me(api, legacy).status_code == 200
    _revoke(api, legacy)
    assert _me(api, legacy).status_code == 401


def test_revocar_requiere_token(api):
    assert api.post("/auth/me/sessions/revoke").status_code == 401


def test_la_cuenta_demo_responde_403(api, monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", True)
    monkeypatch.setattr(settings, "demo_username", "ana")
    monkeypatch.setattr(settings, "demo_password", PASSWORD)
    token = _login(api)
    assert _revoke(api, token).status_code == 403
    assert _me(api, token).status_code == 200


def test_tiene_tope_por_hora(api):
    token = _login(api)
    for _ in range(5):
        token = _revoke(api, token).json()["access_token"]
    response = _revoke(api, token)
    assert response.status_code == 429
    assert "Retry-After" in response.headers


def test_cambiar_la_contrasena_cierra_las_demas_sesiones(api):
    este, otro = _login(api), _login(api)
    response = api.post(
        "/auth/me/password",
        headers={"Authorization": f"Bearer {este}"},
        json={"current_password": PASSWORD, "new_password": "OtraClave98765"},
    )
    assert response.status_code == 200
    assert _me(api, este).status_code == 401
    assert _me(api, otro).status_code == 401
    assert _me(api, response.json()["access_token"]).status_code == 200
