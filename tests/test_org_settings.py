"""Ajustes de la organización: la velocidad máxima de la flota."""

import importlib.util
from datetime import UTC, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient

from source.database.database import get_db
from source.main import app
from source.models.truck import TrackingPoint, Truck
from source.models.user import User
from source.services.auth import get_current_user

ROOT = Path(__file__).resolve().parent.parent
MIGRATION = ROOT / "alembic" / "versions" / "b4c8d1e6f2a9_add_speed_limit_to_organizations.py"


def _user(db_session, org, username, role):
    user = User(
        username=username,
        email=f"{username}@example.com",
        full_name=username.title(),
        hashed_password="x",
        organization_id=org.id,
        role=role,
    )
    db_session.add(user)
    db_session.commit()
    return user


@pytest.fixture()
def users(db_session, test_org, test_org2):
    return {
        "admin": _user(db_session, test_org, "ana", "org_admin"),
        "member": _user(db_session, test_org, "beto", "member"),
        "platform": _user(db_session, test_org, "root", "platform_admin"),
        "other_admin": _user(db_session, test_org2, "carla", "org_admin"),
    }


@pytest.fixture()
def as_user(db_session, users):
    """Devuelve un cliente autenticado como el usuario pedido."""
    app.dependency_overrides[get_db] = lambda: db_session
    with TestClient(app) as client:

        def _as(name):
            app.dependency_overrides[get_current_user] = lambda: users[name]
            return client

        yield _as
    app.dependency_overrides.clear()


def _url(org):
    return f"/organizations/{org.id}/settings"


@pytest.mark.parametrize("name", ["admin", "member", "platform"])
def test_cualquier_integrante_lee_el_limite_por_defecto(as_user, test_org, name):
    response = as_user(name).get(_url(test_org))
    assert response.status_code == 200
    assert response.json() == {
        "speed_limit_kmh": 90,
        "stale_after_min": 10,
        "idle_below_kmh": 3,
    }


def test_la_plataforma_lee_cualquier_organizacion(as_user, test_org2):
    assert as_user("platform").get(_url(test_org2)).status_code == 200


@pytest.mark.parametrize("name", ["admin", "member"])
def test_organizacion_ajena_responde_404(as_user, test_org2, name):
    assert as_user(name).get(_url(test_org2)).status_code == 404


def test_organizacion_inexistente_responde_404(as_user):
    assert as_user("platform").get("/organizations/9999/settings").status_code == 404


def test_leer_requiere_autenticacion(client, test_org):
    app.dependency_overrides.pop(get_current_user)
    assert client.get(_url(test_org)).status_code == 401


def test_el_admin_cambia_el_limite(as_user, db_session, test_org, test_org2):
    client = as_user("admin")
    response = client.patch(_url(test_org), json={"speed_limit_kmh": 80})
    assert response.status_code == 200
    assert response.json()["speed_limit_kmh"] == 80
    assert client.get(_url(test_org)).json()["speed_limit_kmh"] == 80
    db_session.refresh(test_org2)
    assert test_org2.speed_limit_kmh == 90


@pytest.mark.parametrize("name", ["member", "platform"])
def test_solo_un_org_admin_cambia_el_limite(as_user, test_org, name):
    response = as_user(name).patch(_url(test_org), json={"speed_limit_kmh": 80})
    assert response.status_code == 403


def test_cambiar_una_organizacion_ajena_responde_404(as_user, db_session, test_org2):
    response = as_user("admin").patch(_url(test_org2), json={"speed_limit_kmh": 80})
    assert response.status_code == 404
    db_session.refresh(test_org2)
    assert test_org2.speed_limit_kmh == 90


@pytest.mark.parametrize("value", [20, 160])
def test_los_extremos_del_rango_son_validos(as_user, test_org, value):
    response = as_user("admin").patch(_url(test_org), json={"speed_limit_kmh": value})
    assert response.status_code == 200


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"speed_limit_kmh": None},
        {"speed_limit_kmh": 19},
        {"speed_limit_kmh": 161},
        {"speed_limit_kmh": 90.5},
        {"speed_limit_kmh": "rápido"},
        {"speed_limit_kmh": 80, "name": "Otra"},
    ],
)
def test_entradas_invalidas_responden_422(as_user, test_org, body):
    assert as_user("admin").patch(_url(test_org), json=body).status_code == 422


def test_el_estado_en_vivo_usa_el_limite_de_cada_organizacion(
    as_user, db_session, test_org, test_org2
):
    test_org.speed_limit_kmh = 60
    test_org2.speed_limit_kmh = 120
    db_session.add_all(
        [
            Truck(id=1, plate="AAA111", organization_id=test_org.id),
            Truck(id=2, plate="BBB222", organization_id=test_org2.id),
        ]
    )
    now = datetime.now(UTC)
    db_session.add_all(
        [
            TrackingPoint(
                truck_id=truck_id, lat=-31.4, long=-64.2, speed=100.0, heading=0.0,
                recorded_at=now, received_at=now,
            )
            for truck_id in (1, 2)
        ]
    )
    db_session.commit()

    assert as_user("member").get("/trucks/live").json()[0]["status"] == "alert"
    assert as_user("other_admin").get("/trucks/live").json()[0]["status"] == "move"

    # Igualar el límite no es excederlo.
    as_user("admin").patch(_url(test_org), json={"speed_limit_kmh": 100})
    assert as_user("member").get("/trucks/live").json()[0]["status"] == "move"


def _load_migration():
    spec = importlib.util.spec_from_file_location("migracion_speed_limit", MIGRATION)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_la_migracion_agrega_el_limite_con_check_y_se_revierte():
    migration = _load_migration()
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE organizations (id INTEGER PRIMARY KEY, name VARCHAR)"))
        conn.execute(sa.text("INSERT INTO organizations (name) VALUES ('Vieja')"))
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()

        assert conn.execute(sa.text("SELECT speed_limit_kmh FROM organizations")).scalar() == 90
        with pytest.raises(sa.exc.IntegrityError):
            conn.execute(sa.text("UPDATE organizations SET speed_limit_kmh = 200"))

        with Operations.context(MigrationContext.configure(conn)):
            migration.downgrade()

        columns = {c["name"] for c in sa.inspect(conn).get_columns("organizations")}
        assert columns == {"id", "name"}
        assert conn.execute(sa.text("SELECT count(*) FROM organizations")).scalar() == 1


def test_la_migracion_es_la_unica_cabeza():
    cfg = Config()
    cfg.set_main_option("script_location", str(ROOT / "alembic"))

    assert ScriptDirectory.from_config(cfg).get_heads() == ["d8f1b3a6c2e4"]
