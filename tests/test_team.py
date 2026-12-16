"""Equipo: integrantes de la organización y cuentas deshabilitadas."""

import pytest
from fastapi.testclient import TestClient

from source.database.config import settings
from source.database.database import get_db
from source.main import app
from source.models.user import User
from source.services.auth import hash_password

PASSWORD = "SeguraABC1234"


def _user(db_session, org, username, role="member"):
    user = User(
        username=username,
        email=f"{username}@example.com",
        full_name=username.title(),
        hashed_password=hash_password(PASSWORD),
        organization_id=org.id,
        role=role,
    )
    db_session.add(user)
    db_session.commit()
    return user


def _login(client, username, password=PASSWORD):
    return client.post("/auth/login", data={"username": username, "password": password})


def _auth(client, username):
    return {"Authorization": f"Bearer {_login(client, username).json()['access_token']}"}


@pytest.fixture()
def team(db_session, test_org, test_org2):
    """Una organización con admin, miembro y cuenta de plataforma, y otra ajena."""
    return {
        "org": test_org,
        "other_org": test_org2,
        "admin": _user(db_session, test_org, "ana", "org_admin"),
        "member": _user(db_session, test_org, "beto"),
        "platform": _user(db_session, test_org, "root", "platform_admin"),
        "stranger": _user(db_session, test_org2, "carla"),
    }


@pytest.fixture()
def raw_client(db_session, team):
    """Autenticación real con JWT; sólo se reemplaza la base."""
    app.dependency_overrides[get_db] = lambda: db_session
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


@pytest.fixture()
def admin(raw_client):
    raw_client.headers.update(_auth(raw_client, "ana"))
    return raw_client


def _url(team, user=None):
    base = f"/organizations/{team['org'].id}/members"
    return base if user is None else f"{base}/{team[user].id}"


def test_me_includes_organization_id(admin, team):
    assert admin.get("/auth/me").json()["organization_id"] == team["org"].id


def test_list_members_ordered_without_platform_admins(admin, team):
    response = admin.get(_url(team))
    assert response.status_code == 200
    assert response.json() == [
        {
            "id": team[key].id,
            "username": team[key].username,
            "full_name": team[key].full_name,
            "email": team[key].email,
            "role": team[key].role,
            "disabled": False,
        }
        for key in ("admin", "member")
    ]


def test_other_organization_is_not_found(admin, team):
    base = f"/organizations/{team['other_org'].id}/members"
    assert admin.get(base).status_code == 404
    response = admin.patch(f"{base}/{team['stranger'].id}", json={"disabled": True})
    assert response.status_code == 404
    assert team["stranger"].disabled is False


@pytest.mark.parametrize("target", ["stranger", "platform"])
def test_outsiders_and_platform_admins_cannot_be_modified(admin, team, target):
    response = admin.patch(_url(team, target), json={"disabled": True, "role": "member"})
    assert response.status_code == 404
    assert team[target].disabled is False


def test_unknown_user_is_not_found(admin, team):
    assert admin.patch(f"{_url(team)}/9999", json={"disabled": True}).status_code == 404


@pytest.mark.parametrize("username", ["beto", "root"])
def test_only_org_admins_manage_members(raw_client, team, username):
    headers = _auth(raw_client, username)
    assert raw_client.get(_url(team), headers=headers).status_code == 403
    response = raw_client.patch(
        _url(team, "admin"), json={"disabled": True}, headers=headers
    )
    assert response.status_code == 403


def test_members_require_token(raw_client, team):
    assert raw_client.get(_url(team)).status_code == 401


def test_change_role_keeps_the_rest(admin, team):
    response = admin.patch(_url(team, "member"), json={"role": "org_admin"})
    assert response.status_code == 200
    assert response.json()["role"] == "org_admin"
    assert response.json()["disabled"] is False
    response = admin.patch(_url(team, "member"), json={"role": "member"})
    assert response.json()["role"] == "member"


def test_disable_and_enable(admin, team):
    old_token = _auth(admin, "beto")

    response = admin.patch(_url(team, "member"), json={"disabled": True})
    assert response.status_code == 200
    assert response.json()["disabled"] is True
    assert response.json()["role"] == "member"

    blocked = _login(admin, "beto")
    assert blocked.status_code == 403
    assert blocked.json()["detail"] == "Usuario deshabilitado"
    assert _login(admin, "beto", "incorrecta").status_code == 401
    assert admin.get("/auth/me", headers=old_token).status_code == 403

    assert admin.patch(_url(team, "member"), json={"disabled": False}).status_code == 200
    assert _login(admin, "beto").status_code == 200


@pytest.mark.parametrize("payload", [{"disabled": True}, {"role": "member"}])
def test_cannot_modify_own_account(admin, team, payload):
    assert admin.patch(_url(team, "admin"), json=payload).status_code == 400
    assert team["admin"].role == "org_admin"
    assert team["admin"].disabled is False


@pytest.mark.parametrize(
    "payload",
    [
        {"role": None},
        {"disabled": None},
        {"role": "platform_admin"},
        {"role": "otro"},
        {"disabled": "quizás"},
        {"organization_id": 2},
        {"disabled": True, "username": "otro"},
    ],
)
def test_update_rejects_invalid_payload(admin, team, payload):
    assert admin.patch(_url(team, "member"), json=payload).status_code == 422


def test_demo_account_is_protected(admin, team, monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", True)
    monkeypatch.setattr(settings, "demo_username", "beto")
    monkeypatch.setattr(settings, "demo_password", PASSWORD)
    response = admin.patch(_url(team, "member"), json={"disabled": True})
    assert response.status_code == 403
    assert team["member"].disabled is False
